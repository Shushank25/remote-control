"""Change detection and adaptive frame rate: encode only changed frames."""
from __future__ import annotations

import time

import numpy as np

from remotecontrol.capture import CaptureSource
from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig, frames_differ


class FakeCapture(CaptureSource):
    """A screen that only changes when the test changes it."""

    def __init__(self, width: int = 160, height: int = 120):
        self.width = width
        self.height = height
        self.frame = np.zeros((height, width, 3), dtype=np.uint8)
        self.grabs = 0

    def grab(self) -> np.ndarray:
        self.grabs += 1
        return self.frame.copy()


def _poll_for(client, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        client.poll(0.01)


def _poll_until(client, predicate, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        client.poll(0.01)
        if predicate():
            return True
    return predicate()


def _host(cap: FakeCapture) -> Host:
    h = Host(HostConfig(
        port=0, width=cap.width, height=cap.height, fps=30, bitrate=500_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264", lan_beacon=False,
    ))
    h.capture = cap
    return h


def test_frames_differ_small_change_outside_sample():
    a = np.zeros((64, 64, 3), dtype=np.uint8)
    b = a.copy()
    b[3, 5, 0] = 1  # not on the 8-pixel sample grid
    assert frames_differ(a, b) is True
    b[3, 5, 0] = 0
    assert frames_differ(a, b) is False
    b[0, 0, 2] = 9  # on the sample grid
    assert frames_differ(a, b) is True


def test_frames_differ():
    a = np.zeros((4, 4, 3), dtype=np.uint8)
    b = a.copy()
    assert frames_differ(None, a) is True      # no last frame yet
    assert frames_differ(a, b) is False        # same picture
    b[1, 2, 0] = 1
    assert frames_differ(a, b) is True         # one pixel changed
    assert frames_differ(a, np.zeros((2, 2, 3), dtype=np.uint8)) is True


def test_static_screen_sends_one_frame_then_stops():
    cap = FakeCapture()
    h = _host(cap)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            assert _poll_until(c, lambda: h.stats_snapshot()["frames_sent"] >= 1)
            _poll_for(c, 0.3)
            st = h.stats_snapshot()
            # The first frame goes out once. The same picture is not encoded
            # or sent again, so the frame count stays at one.
            assert st["frames_sent"] == 1, st
            assert st["frames_unchanged"] >= 3, st
            assert cap.grabs >= 5  # capture keeps looking at the screen
            # A change on the screen goes out at once.
            cap.frame[10, 10] = (255, 255, 255)
            assert _poll_until(c, lambda: h.stats_snapshot()["frames_sent"] >= 2)
            _poll_for(c, 0.3)
            # Still again: no more frames after the changed one.
            assert h.stats_snapshot()["frames_sent"] == 2
            assert c.stats.frames_received >= 2
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_moving_screen_streams_frames():
    class MovingCapture(FakeCapture):
        def grab(self) -> np.ndarray:
            self.grabs += 1
            self.frame[0, self.grabs % self.width] = (0, 0, 255)
            return self.frame.copy()

    cap = MovingCapture()
    h = _host(cap)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(), decode=False)
        try:
            assert c.connect(3.0)
            _poll_for(c, 0.5)
            st = h.stats_snapshot()
            # A changing screen still streams at about the frame rate.
            assert st["frames_sent"] >= 8, st
            assert st["frames_unchanged"] == 0, st
        finally:
            c.close()
    finally:
        h.stop()


def test_keyframe_request_sends_same_picture_again():
    cap = FakeCapture()
    h = _host(cap)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            assert _poll_until(c, lambda: h.stats_snapshot()["keyframes_sent"] >= 1)
            _poll_for(c, 0.3)
            keys_before = h.stats_snapshot()["keyframes_sent"]
            # A keyframe request (for example after a lost fragment) must go
            # out even when the screen did not change.
            c._request_keyframe()
            assert _poll_until(
                c, lambda: h.stats_snapshot()["keyframes_sent"] > keys_before
            )
            assert h.stats_snapshot()["frames_sent"] >= 2
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_prepare_frame_reuses_result_for_same_raw_object():
    from remotecontrol.host import Host, HostConfig

    h = Host(HostConfig(
        port=0, width=64, height=48, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264",
    ))
    try:
        calls = []
        real = h.encoder.prepare

        def counting(raw):
            calls.append(1)
            return real(raw)

        h.encoder.prepare = counting
        raw = h.capture.grab()
        a = h._prepare_frame(raw)
        b = h._prepare_frame(raw)     # same object: no second prepare
        assert a is b
        assert len(calls) == 1
        other = h.capture.grab()      # new object: prepare runs again
        c = h._prepare_frame(other)
        assert c is not a
        assert len(calls) == 2
    finally:
        h.encoder.close()
