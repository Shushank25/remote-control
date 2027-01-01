"""H.264 encode/decode with low-latency settings.

Software path: libx264 with zero-latency tune, no B-frames, no lookahead.
Hardware path (used when available): NVENC, Intel Quick Sync, AMD AMF, or
Media Foundation, with the same low-latency goals (no B-frames, no lookahead,
fast preset). "auto" probes hardware encoders in order, then falls back to
libx264. Every candidate is test-opened and test-encoded before it is used,
because a registered encoder does not mean the hardware works.

All encoders output Annex B (start codes), which the protocol and the phone
decoder expect.
"""
from __future__ import annotations

import time
from fractions import Fraction
from typing import List, Optional

import av
import numpy as np

# Encoder names -> low-latency options. Only the options listed for each
# encoder are set, because unsupported options can make open() fail.
ENCODER_OPTIONS = {
    "libx264": {
        "preset": "ultrafast",
        "tune": "zerolatency",
        "keyint_min": "600",
        "sc_threshold": "0",
        "x264-params": "aud=1:rc-lookahead=0:sync-lookahead=0",
        "nal-hrd": "cbr",
    },
    "h264_nvenc": {
        "preset": "p1",
        "tune": "ull",
        "rc": "cbr",
        "bf": "0",
        "rc-lookahead": "0",
        "profile": "high",
    },
    "h264_qsv": {
        "preset": "veryfast",
        "async_depth": "1",
        "bf": "0",
        "look_ahead": "0",
        "profile": "high",
    },
    "h264_amf": {
        "usage": "ultralowlatency",
        "quality": "speed",
        "bf": "0",
    },
    "h264_mf": {
        "rate_control": "cbr",
        "scenario": "display_remoting",
        "low_latency": "1",
    },
    "libx265": {
        "preset": "ultrafast",
        "tune": "zerolatency",
        "forced-idr": "1",
        "x265-params": "log-level=error:bframes=0:rc-lookahead=0",
    },
    "hevc_nvenc": {
        "preset": "p1",
        "tune": "ull",
        "rc": "cbr",
        "bf": "0",
        "rc-lookahead": "0",
    },
    "hevc_qsv": {
        "preset": "veryfast",
        "async_depth": "1",
        "bf": "0",
        "look_ahead": "0",
        # Without this, a forced keyframe after the first is a TRAIL_R
        # picture, not an IDR. The self-test and a phone that lost frames
        # both need a real keyframe.
        "forced_idr": "1",
    },
    "hevc_amf": {
        "usage": "ultralowlatency",
        "quality": "speed",
        "bf": "0",
    },
}

# Order for "auto". Hardware first, then the software fallback (libx264).
# h264_mf is left out on purpose: its keyframes did not decode alone in the
# test on this laptop (it needs extradata/delay). It stays available by name.
AUTO_ORDER = ("h264_nvenc", "h264_qsv", "h264_amf")

# Order for --probe-encoders (#91): every known H.264 encoder, then libx264.
PROBE_ORDER = ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libx264")

# HEVC encoders (Phase 2b). libx265 is the software fallback; libx264 stays
# the last fallback when no HEVC encoder works.
HEVC_ENCODERS = ("hevc_nvenc", "hevc_qsv", "hevc_amf", "libx265")
HEVC_AUTO_ORDER = ("hevc_nvenc", "hevc_qsv", "hevc_amf")


def is_hevc_name(name: str) -> bool:
    return (name or "").strip().lower() in HEVC_ENCODERS


def contains_hevc_keyframe(data: bytes) -> bool:
    """True when an Annex B HEVC stream has an IDR or CRA slice.

    HEVC NAL type = (first header byte >> 1) & 0x3F. Types 19 (IDR_W_RADL),
    20 (IDR_N_LP) and 21 (CRA_NUT) start a picture that decodes alone.
    """
    n = len(data)
    i = 0
    while i + 4 < n:
        if data[i] == 0 and data[i + 1] == 0:
            if data[i + 2] == 1:
                hdr = i + 3
            elif data[i + 2] == 0 and data[i + 3] == 1:
                hdr = i + 4
            else:
                i += 1
                continue
            if hdr + 1 < n:
                nal_type = (data[hdr] >> 1) & 0x3F
                if nal_type in (19, 20, 21):
                    return True
            i = hdr + 2
            continue
        i += 1
    return False


def _cv2():
    """OpenCV if it is installed (it comes with `dxcam[cv2]` on Windows)."""
    try:
        import cv2  # type: ignore
    except ImportError:
        return None
    return cv2


class H264Encoder:
    def __init__(
        self,
        width: int,
        height: int,
        fps: int = 60,
        bitrate: int = 4_000_000,
        gop: Optional[int] = None,
        encoder: str = "libx264",
        codec: str = "h264",
    ):
        self.width = width
        self.height = height
        self.fps = fps
        self.bitrate = bitrate
        self.gop = gop or fps * 10
        self.name = "libx264"
        self.fallback_reason: Optional[str] = None
        self.bench_ms: Optional[float] = None
        self.codec = None

        wanted = (encoder or "auto").strip().lower()
        want_hevc = (codec or "h264").strip().lower() == "hevc"
        auto_order = (HEVC_AUTO_ORDER + ("libx265",)) if want_hevc else AUTO_ORDER
        if wanted in ("auto", ""):
            # Measure each usable encoder on a desktop-like pattern and take
            # the fastest. Hardware is not always faster: Intel QSV on a
            # software NV12 upload measured slower than libx264 on the test
            # laptop (21 ms vs 17 ms per 1080p frame).
            best_name = None
            best_ms = float("inf")
            for name in auto_order:
                try:
                    ms = self._bench(name)
                except Exception as exc:  # missing hardware or rejected options
                    self.fallback_reason = f"{name}: {exc}"
                    self._close_quietly()
                    continue
                if ms < best_ms:
                    best_name, best_ms = name, ms
            if best_name is None:
                # No HEVC encoder worked: fall back to H.264 (libx264).
                best_name = "libx264"
                best_ms = self._bench("libx264")
            self._open(best_name)
            self.name = best_name
            self.video_codec = "hevc" if is_hevc_name(best_name) else "h264"
            self.bench_ms = round(best_ms, 2)
            return

        candidates = [] if wanted == "libx264" else [wanted]
        for name in candidates:
            try:
                self._open(name)
                self.name = name
                self.video_codec = "hevc" if is_hevc_name(name) else "h264"
                return
            except Exception as exc:  # hardware missing or options rejected
                self.fallback_reason = f"{name}: {exc}"
                self._close_quietly()
        self._open("libx264")
        self.name = "libx264"
        self.video_codec = "h264"

    @classmethod
    def measure(cls, name: str, width: int, height: int, fps: int = 30,
                bitrate: int = 4_000_000, frames: int = 6) -> float:
        """Open `name` (no fallback) and time `frames` encodes. Returns ms/frame."""
        enc = cls(width, height, fps=fps, bitrate=bitrate, encoder=name)
        try:
            if enc.name != name:
                raise RuntimeError(enc.fallback_reason or f"fell back to {enc.name}")
            return enc._bench(name, frames)
        finally:
            enc.close()

    def _pattern(self) -> np.ndarray:
        """A desktop-like frame: smooth gradient, colour patch, text-like noise."""
        cache = getattr(self, "_pattern_cache", None)
        if cache is None:
            h, w = self.height, self.width
            grad = np.empty((h, w, 3), dtype=np.uint8)
            grad[:, :, 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
            grad[:, :, 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
            grad[:, :, 2] = 40
            # A few sharp-edged "window" blocks and fine stripes.
            grad[h // 8: h // 2, w // 10: w // 2, 2] = 190
            stripe = ((np.arange(w) // 4) % 2).astype(bool)
            grad[h // 2: (h * 5) // 8] = grad[h // 2: (h * 5) // 8] * 0.6 + 100 * stripe[None, :, None]
            cache = grad.astype(np.uint8)
            self._pattern_cache = cache
        return cache

    def _bench(self, name: str, frames: int = 6) -> float:
        self._open(name)
        frame = self._pattern()
        for _ in range(2):
            self.encode(frame)
        t0 = time.perf_counter()
        for _ in range(frames):
            self.encode(frame)
        ms = (time.perf_counter() - t0) * 1000.0 / frames
        self._close_quietly()
        return ms

    def _open(self, name: str) -> None:
        options = dict(ENCODER_OPTIONS.get(name, {}))
        if name == "libx264":
            options["g"] = str(self.gop)
            options["keyint_min"] = str(self.gop)
        else:
            options["g"] = str(self.gop)
        codec = av.CodecContext.create(name, "w")
        codec.width = self.width
        codec.height = self.height
        codec.time_base = Fraction(1, self.fps)
        codec.framerate = Fraction(self.fps, 1)
        codec.pix_fmt = "yuv420p" if name in ("libx264", "libx265") else "nv12"
        codec.bit_rate = self.bitrate
        codec.gop_size = self.gop
        codec.max_b_frames = 0
        codec.options = options
        codec.open()
        self.codec = codec
        self._pts = 0
        self._force_key = True
        # One-frame test: a registered encoder can still fail to encode.
        test = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        try:
            self.encode(test)
            if is_hevc_name(name):
                # Some HEVC encoders (for example hevc_qsv on a machine without
                # real Quick Sync) return tiny packets with no keyframe. Reject
                # them here, so "auto" falls back to a working encoder.
                self._force_key = True
                blob = b"".join(self.encode(self._pattern()))
                if not contains_hevc_keyframe(blob):
                    raise RuntimeError("test encode produced no HEVC keyframe")
        except Exception as exc:
            raise RuntimeError(f"test encode failed: {exc}") from exc
        self._pts = 0
        self._force_key = True

    def force_keyframe(self) -> None:
        self._force_key = True

    def set_bitrate(self, bitrate: int) -> bool:
        """Change the target bitrate on the open encoder, with no rebuild.

        Both libx264 and libx265 read ``bit_rate`` on each frame. Returns
        False when the codec is closed or rejects the new value.
        """
        codec = self.codec
        if codec is None or bitrate <= 0:
            return False
        try:
            codec.bit_rate = bitrate
        except Exception:
            return False
        self.bitrate = bitrate
        return True

    def prepare(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Convert a BGR frame to the form this encoder wants.

        libx264 wants yuv420p; cv2 converts in about 2 ms, while swscale
        inside libav takes about 8 ms for a 1080p frame. The host calls this
        on the capture thread, so the video loop only encodes.
        """
        if frame_bgr.ndim == 2 or frame_bgr.shape[:2] != (self.height, self.width):
            # Already converted, or not the size this encoder was built for.
            return frame_bgr
        if self.name in ("libx264", "libx265") and self.width % 2 == 0 and self.height % 2 == 0:
            cv2 = _cv2()
            if cv2 is not None:
                return cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2YUV_I420)
        return frame_bgr

    def encode(self, frame: np.ndarray) -> List[bytes]:
        frame = self.prepare(frame)
        if frame.ndim == 2:
            # yuv420p from prepare(): a flat I420 array.
            vf = av.VideoFrame.from_ndarray(frame, format="yuv420p")
        else:
            vf = av.VideoFrame.from_ndarray(frame, format="bgr24")
            if self.name not in ("libx264", "libx265"):
                # Hardware encoders take NV12; swscale converts and uploads.
                vf = vf.reformat(format="nv12")
        vf.pts = self._pts
        vf.time_base = Fraction(1, self.fps)
        self._pts += 1
        if self._force_key:
            vf.pict_type = av.video.frame.PictureType.I
            self._force_key = False
        packets = self.codec.encode(vf)
        return [bytes(p) for p in packets]

    def flush(self) -> List[bytes]:
        return [bytes(p) for p in self.codec.encode(None)]

    def _close_quietly(self) -> None:
        codec = getattr(self, "codec", None)
        if codec is not None:
            try:
                codec.close()
            except Exception:
                pass
        self.codec = None

    def close(self) -> None:
        self._close_quietly()


def probe_encoders(width: int = 1280, height: int = 720, fps: int = 30,
                   bitrate: int = 4_000_000, frames: int = 6):
    """Try each known encoder on a test pattern (#91). Never raises.

    Returns a list of dicts: name, ok, ms (ms per frame, None if it failed),
    error (text or None). The fastest encoder is the first `ok` one in order
    of speed, low to high.
    """
    results = []
    for name in PROBE_ORDER:
        try:
            ms = H264Encoder.measure(name, width, height, fps, bitrate, frames)
            results.append({"name": name, "ok": True, "ms": round(ms, 2), "error": None})
        except Exception as exc:
            results.append({"name": name, "ok": False, "ms": None, "error": str(exc)})
    return results


def format_probe(results) -> str:
    """One line per encoder: name, ok or no, ms per frame or the error."""
    lines = []
    for r in results:
        if r["ok"]:
            lines.append(f"{r['name']:<12} ok   {r['ms']:.2f} ms/frame")
        else:
            lines.append(f"{r['name']:<12} no   {r['error']}")
    return "\n".join(lines)



def contains_idr(annexb: bytes) -> bool:
    """True if an Annex-B access unit contains an IDR slice (NAL type 5)."""
    i = annexb.find(b"\x00\x00\x00\x01")
    while i != -1:
        if i + 4 < len(annexb):
            nal_type = annexb[i + 4] & 0x1F
            if nal_type == 5:
                return True
        i = annexb.find(b"\x00\x00\x00\x01", i + 4)
    i = annexb.find(b"\x00\x00\x01")
    while i != -1:
        if i + 3 < len(annexb) and annexb[i + 3] & 0x1F == 5 and (
            i == 0 or annexb[i - 1] != 0
        ):
            return True
        i = annexb.find(b"\x00\x00\x01", i + 3)
    return False


class H264Decoder:
    """Software H.264 / HEVC decoder. Android uses MediaCodec low-latency instead."""

    def __init__(self, codec: str = "h264"):
        self.codec_name = "hevc" if (codec or "h264").strip().lower() == "hevc" else "h264"
        self.codec = av.CodecContext.create(self.codec_name, "r")
        self.codec.options = {"flags": "low_delay", "threads": "1"}
        self.codec.open()
        self.last_frame: Optional[np.ndarray] = None
        # True after a frame loss, until the next IDR keyframe arrives.
        self._waiting_key = False

    def mark_loss(self) -> None:
        """Note a lost frame. Skip P-frames until the next keyframe."""
        self._waiting_key = True

    def decode(self, data: bytes) -> List[np.ndarray]:
        if self._waiting_key:
            key = contains_hevc_keyframe(data) if self.codec_name == "hevc" else contains_idr(data)
            if not key:
                # A P-frame needs its reference frames. Decoding one after a
                # loss can crash inside libav, so skip it and ask for an IDR.
                return []
            self._waiting_key = False
        out: List[np.ndarray] = []
        for frame in self.codec.decode(av.Packet(data)):
            out.append(frame.to_ndarray(format="bgr24"))
        return out

    def close(self) -> None:
        try:
            self.codec.close()
        except Exception:
            pass
