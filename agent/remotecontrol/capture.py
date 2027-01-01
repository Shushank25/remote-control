"""Screen capture sources.

Backends:
  synthetic : generated test pattern, works everywhere (used in tests/bench)
  mss       : X11/Wayland desktop capture through the `mss` package (optional)
  dxgis     : Windows DXGI Desktop Duplication through `dxcam` (optional)

`synthetic` and `mss` are tested in the sandbox (`mss` against Xvfb). `dxgis`
is a thin adapter with no automated test. docs/TESTING.md records its runs on
real Windows hardware.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

import numpy as np


class MonitorError(ValueError):
    """The chosen monitor does not exist."""


class CaptureLost(RuntimeError):
    """The capture stopped (for example DXGI access lost). Rebuild it."""


class CaptureSource(ABC):
    width: int
    height: int
    # Place of the picture on the desktop, so the pointer lands on this monitor.
    left: int = 0
    top: int = 0

    @abstractmethod
    def grab(self) -> np.ndarray:
        """Return the next frame as an HxWx3 BGR uint8 array."""

    def close(self) -> None:
        pass


class SyntheticCapture(CaptureSource):
    """Deterministic moving test pattern in BGR, cheap enough for 60+ fps."""

    def __init__(self, width: int = 1280, height: int = 720):
        self.width = width
        self.height = height
        self.frame_index = 0
        base = np.empty((height, width, 3), dtype=np.uint8)
        # Static gradient background so encoders see realistic texture.
        xs = np.linspace(0, 255, width, dtype=np.uint8)
        ys = np.linspace(0, 255, height, dtype=np.uint8)
        base[:, :, 0] = xs[None, :]
        base[:, :, 1] = ys[:, None]
        base[:, :, 2] = 80
        self._base = base

    def grab(self) -> np.ndarray:
        i = self.frame_index
        self.frame_index += 1
        img = self._base.copy()
        # Moving bar: exercises per-frame change.
        bar = (i * 12) % self.width
        img[:, bar : bar + 24] = (255, 255, 255)
        # Moving block with a binary stamp of the frame counter.
        y0, x0 = 40, 40
        img[y0 : y0 + 64, x0 : x0 + 64] = (20, 20, 20)
        for bit in range(16):
            if (i >> bit) & 1:
                by = y0 + 8 + (bit // 8) * 28
                bx = x0 + 8 + (bit % 8) * 7
                img[by : by + 20, bx : bx + 5] = (0, 255, 0)
        return img


# Per monitor: (ok, reason). The reason is empty when ok is True.
_DXGI_PROBE: dict[int, tuple[bool, str]] = {}


def _probe_reason(returncode: int, stderr: str) -> str:
    """One line that tells why the DXGI probe child failed."""
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    if lines:
        return lines[-1]
    code = int(returncode) & 0xFFFFFFFF
    return f"the probe process ended with code 0x{code:08X} and no message"


def dxgi_probe(monitor: int) -> tuple[bool, str]:
    """Test DXGI in a child process and return (ok, reason).

    dxcam can die with an access violation inside comtypes Release() when
    DXGI cannot open the desktop (locked screen, no output, another app holds
    the duplication). That crash cannot be caught in this process. The child
    exits non-zero on a failure, and the reason comes from its error output,
    so the host can say why it uses mss instead.
    """
    if monitor in _DXGI_PROBE:
        return _DXGI_PROBE[monitor]
    code = (
        "from remotecontrol.capture import DxgiCapture\n"
        f"c = DxgiCapture({int(monitor)})\n"
        "f = c.grab()\n"
        "assert f is not None\n"
        "c.close()\n"
    )
    agent_dir = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ)
    env["PYTHONPATH"] = agent_dir + os.pathsep + env.get("PYTHONPATH", "")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        res = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            timeout=15,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=flags,
        )
        ok = res.returncode == 0
        reason = "" if ok else _probe_reason(res.returncode, res.stderr)
    except subprocess.TimeoutExpired:
        ok, reason = False, "the probe did not finish in 15 s"
    except Exception as exc:
        ok, reason = False, f"the probe could not start: {exc}"
    _DXGI_PROBE[monitor] = (ok, reason)
    return ok, reason


def dxgi_available(monitor: int) -> bool:
    """True when the DXGI probe for this monitor came back ok."""
    return dxgi_probe(monitor)[0]


def _cv2():
    """OpenCV if it is installed (it comes with `dxcam[cv2]`)."""
    try:
        import cv2  # type: ignore
    except Exception:
        return None
    return cv2


class MssCapture(CaptureSource):
    """Desktop capture through mss. Tested path: Linux X11 (needs DISPLAY)."""

    def __init__(self, monitor: int = 0, region: Optional[dict] = None):
        import mss  # type: ignore

        if sys.platform == "win32":
            # mss copies the screen with BitBlt + CAPTUREBLT on Windows. That hides
            # and redraws the hardware cursor on every grab, so the cursor blinks
            # in the stream. Clear the flag so BitBlt copies with SRCCOPY only.
            from mss.windows import gdi as mss_gdi  # type: ignore

            mss_gdi.CAPTUREBLT = 0

        self._sct = mss.mss()
        # The first entry is the whole desktop, the monitors follow.
        count = len(self._sct.monitors) - 1
        if monitor >= count:
            self._sct.close()
            raise MonitorError(f"no monitor {monitor}: there are {count}, numbered from 0")
        mon = self._sct.monitors[monitor + 1 if monitor >= 0 else 0]
        self._region = region or {
            "left": mon["left"],
            "top": mon["top"],
            "width": mon["width"],
            "height": mon["height"],
        }
        self.left = int(self._region["left"])
        self.top = int(self._region["top"])
        self.width = int(self._region["width"])
        self.height = int(self._region["height"])

    def grab(self) -> np.ndarray:
        shot = self._sct.grab(self._region)
        arr = np.asarray(shot)  # BGRA
        # arr[:, :, :3] is a strided view (4 bytes/pixel). Passing that view
        # to the encoder costs ~40 ms of numpy conversion per 1080p frame,
        # while OpenCV drops the alpha channel in ~2 ms into a contiguous
        # frame. Fall back to a plain copy when OpenCV is missing.
        cv2 = _cv2()
        if cv2 is not None:
            return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
        return np.ascontiguousarray(arr[:, :, :3])

    def close(self) -> None:
        self._sct.close()


class DxgiCapture(CaptureSource):
    """Windows DXGI Desktop Duplication through dxcam. UNTESTED in sandbox."""

    def __init__(self, monitor: int = 0, target_fps: int = 60):
        import dxcam  # type: ignore

        self._monitor = monitor
        self.width = 0
        self.height = 0
        self._cam = None
        try:
            self._cam = dxcam.create(output_idx=monitor, output_color="BGR")
            if self._cam is None:
                raise RuntimeError("dxcam could not create a DXGI output")
            # dxcam has no public name for the place of its output.
            place = self._cam._output.desc.DesktopCoordinates
            self.left, self.top = place.left, place.top
            frame = self._cam.grab()
            if frame is None:
                # DXGI opened, but no frame came in time. Another app can hold
                # the screen capture, or the desktop can be locked.
                raise RuntimeError(
                    "DXGI gave no frame: another app may hold the screen capture, "
                    "or the screen is locked"
                )
            self.height, self.width = frame.shape[:2]
            self._last = frame
            self._target_fps = target_fps
        except IndexError:
            self._release_cam()
            raise MonitorError(f"no monitor {monitor} on the first graphics adapter") from None
        except Exception:
            self._release_cam()
            raise

    def grab(self) -> np.ndarray:
        if self._cam is None:
            raise CaptureLost("DXGI camera is closed")
        try:
            frame = self._cam.grab()
        except Exception as exc:
            # Usually DXGI_ERROR_ACCESS_LOST (lock screen, driver reset,
            # display mode change). Stop the camera; the host rebuilds it.
            self._release_cam()
            raise CaptureLost(f"DXGI grab failed: {exc!r}") from None
        if frame is not None:
            self._last = frame
        # DXGI only produces a new frame when the desktop changes. Re-send the
        # last frame so the stream keeps a steady clock.
        return self._last

    def _release_cam(self) -> None:
        """Stop dxcam without its release(), which crashes on some PCs.

        dxcam.release() (and __del__, which calls it) hits a comtypes access
        violation in Release() on this laptop, and the process dies with exit
        127. stop() is safe. Mark the camera released so __del__ skips
        release().
        """
        cam = self._cam
        self._cam = None
        if cam is None:
            return
        try:
            cam.stop()
        except Exception:
            pass
        try:
            cam._is_released = True
        except Exception:
            pass

    def close(self) -> None:
        self._release_cam()


def list_monitors(
    backend: str = "auto",
    width: int = 1280,
    height: int = 720,
) -> list:
    """List the shareable monitors: [{"width", "height", "primary"}, ...].

    The index in the list is the monitor number for create_capture(). The
    first monitor is the main screen when the system tells us (mss has no
    primary flag, so it uses 0). Falls back to one monitor of the given size.
    """
    backend = (backend or "auto").lower()
    if backend != "synthetic":
        try:
            import mss  # type: ignore

            sct = mss.mss()
            try:
                found = [
                    {
                        "width": int(m["width"]),
                        "height": int(m["height"]),
                        "primary": i == 0,
                    }
                    for i, m in enumerate(sct.monitors[1:])
                ]
            finally:
                sct.close()
            if found:
                return found
        except Exception:
            pass
    return [{"width": width, "height": height, "primary": True}]


class ScaledCapture(CaptureSource):
    """Resize another capture source to a requested output size."""

    def __init__(self, source: CaptureSource, width: int, height: int):
        self.source = source
        self.width = width
        self.height = height
        self.left = source.left
        self.top = source.top

    def grab(self) -> np.ndarray:
        frame = self.source.grab()
        if frame.shape[1] == self.width and frame.shape[0] == self.height:
            return frame
        from PIL import Image

        img = Image.fromarray(frame[:, :, ::-1]).resize(
            (self.width, self.height), Image.BILINEAR
        )
        return np.asarray(img)[:, :, ::-1].copy()

    def close(self) -> None:
        self.source.close()


def scale_capture(source: CaptureSource, width: int, height: int) -> CaptureSource:
    """Return source itself if the size matches, else a resized wrapper."""
    if source.width == width and source.height == height:
        return source
    return ScaledCapture(source, width, height)


def create_capture(
    backend: str = "auto",
    width: int = 1280,
    height: int = 720,
    monitor: int = 0,
) -> CaptureSource:
    if monitor < 0:
        raise MonitorError(f"no monitor {monitor}: they are numbered from 0")
    backend = (backend or "auto").lower()
    if backend == "synthetic":
        return SyntheticCapture(width, height)
    if backend == "auto":
        if sys.platform == "win32":
            ok, reason = dxgi_probe(monitor)
            if ok:
                try:
                    return DxgiCapture(monitor)
                except Exception as exc:
                    ok = False
                    reason = f"{type(exc).__name__}: {exc}"
                    _DXGI_PROBE[monitor] = (False, reason)
            if not ok:
                print(
                    f"[host] DXGI capture is not used on monitor {monitor}: {reason}. "
                    "Using mss capture instead.",
                    flush=True,
                )
        try:
            return MssCapture(monitor)
        except MonitorError:
            raise
        except Exception:
            return SyntheticCapture(width, height)
    if backend == "mss":
        return MssCapture(monitor)
    if backend == "dxgi" or backend == "dxgis":
        return DxgiCapture(monitor)
    raise ValueError(f"unknown capture backend {backend!r}")


def capture_fps_timer(fps: int):
    """Yield monotonic deadlines for a fixed-rate capture loop."""
    period = 1e9 / fps
    next_t = time.monotonic_ns()
    while True:
        now = time.monotonic_ns()
        if now < next_t:
            time.sleep((next_t - now) / 1e9)
        yield time.monotonic_ns()
        next_t += int(period)
        # If we fell far behind, resync instead of bursting.
        if time.monotonic_ns() - next_t > int(period * 3):
            next_t = time.monotonic_ns()
