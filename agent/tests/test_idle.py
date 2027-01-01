"""Idle info: T_IDLE does not pause video; change detection skips still frames."""
from __future__ import annotations

import time

import numpy as np
import pytest

from remotecontrol.client import PhoneClient
from remotecontrol.inputs import InputEvent, encode_input
from remotecontrol.protocol import T_INPUT, ProtocolError, pack_idle, unpack_idle

from .helpers import make_host, wait_until


def test_idle_payload_roundtrip():
    assert pack_idle(True) == b"\x01"
    assert pack_idle(False) == b"\x00"
    assert unpack_idle(pack_idle(True)) is True
    assert unpack_idle(pack_idle(False)) is False
    with pytest.raises(ProtocolError):
        unpack_idle(b"\x01\x00")


def _poll_for(client, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        client.poll(0.01)


def _poll_until(client, predicate, timeout_s=2.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        client.poll(0.01)
        if predicate():
            return True
    return predicate()


def _host():
    return make_host(width=320, height=180, fps=30)


def test_idle_keeps_streaming_a_changing_screen():
    """No input from the phone must not stop a video or a download."""
    h = _host()
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            _poll_for(c, 0.5)
            assert c.stats.frames_received >= 5
            c.send_idle(True)
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is True, 2.0)
            # The synthetic screen moves, so frames still go out while idle.
            received_before = c.stats.frames_received
            _poll_for(c, 0.6)
            assert h.stats_snapshot()["frames_sent"] > 0
            assert c.stats.frames_received > received_before
            assert c.decode_errors == 0
            # Input clears the idle flag again.
            c.send_input(InputEvent.mouse_move(1000, 2000))
            _poll_for(c, 0.3)
            assert h.stats_snapshot()["client_idle"] is False
        finally:
            c.close()
    finally:
        h.stop()


def test_idle_still_screen_sends_nothing_until_it_changes():
    """A still screen sends nothing while idle; a change goes out at once."""
    from remotecontrol.capture import CaptureSource
    from remotecontrol.host import Host, HostConfig

    class StillCapture(CaptureSource):
        def __init__(self, width=160, height=120):
            self.width = width
            self.height = height
            self.frame = np.zeros((height, width, 3), dtype=np.uint8)

        def grab(self):
            return self.frame.copy()

    cap = StillCapture()
    h = Host(HostConfig(
        port=0, width=cap.width, height=cap.height, fps=30, bitrate=500_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264", lan_beacon=False,
    ))
    h.capture = cap
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            assert _poll_until(c, lambda: h.stats_snapshot()["frames_sent"] >= 1)
            _poll_for(c, 0.3)
            c.send_idle(True)
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is True, 2.0)
            sent_before = h.stats_snapshot()["frames_sent"]
            _poll_for(c, 0.4)
            assert h.stats_snapshot()["frames_sent"] == sent_before
            # A change on the laptop screen goes out while the phone is idle.
            cap.frame[10, 10] = (255, 255, 255)
            assert _poll_until(c, lambda: h.stats_snapshot()["frames_sent"] > sent_before)
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_client_sends_idle_after_timeout_and_resumes_on_input():
    h = _host()
    try:
        h.start()
        c = PhoneClient(
            "127.0.0.1", h.address[1], h.code, h.host_id.hex(), idle_after_s=0.4
        )
        try:
            assert c.connect(3.0)
            c.send_input(InputEvent.mouse_move(10, 10))
            _poll_for(c, 0.15)
            assert c.idle is False
            assert h.stats_snapshot()["client_idle"] is False
            # No input for 0.4 s: the client tells the host.
            assert _poll_until(c, lambda: c.idle is True, 2.0)
            assert c.idle_sent == 1
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is True, 2.0)
            # Any input clears idle again.
            c.send_input(InputEvent.mouse_move(20, 20))
            assert c.idle is False
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is False, 2.0)
        finally:
            c.close()
    finally:
        h.stop()


def test_input_alone_clears_idle_when_idle_zero_is_lost():
    """Even if T_IDLE(0) is lost, an input packet clears the idle flag."""
    h = _host()
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            c.send_idle(True)
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is True, 2.0)
            # Send the input packet directly, without the client's T_IDLE(0).
            seq = c._input_seq + 1
            c._input_seq = seq
            payload = encode_input(seq, InputEvent.mouse_move(30, 30))
            c.sock.sendto(c.c2h.seal(T_INPUT, payload), c.host_addr)
            assert wait_until(lambda: h.stats_snapshot()["client_idle"] is False, 2.0)
        finally:
            c.close()
    finally:
        h.stop()
