"""Phase 1b: T_STATS feedback packet and host bitrate control."""
from __future__ import annotations

import time

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.protocol import (
    CAP_FEEDBACK,
    STATS_BITRATE_MAX,
    STATS_SIZE,
    ProtocolError,
    pack_stats,
    unpack_stats,
)


def _host(bitrate: int = 1_000_000):
    return Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=bitrate,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264",
    ))


def test_pack_and_unpack_stats_roundtrip():
    raw = pack_stats(30, 2, 1500, 4000, 12000, 2_000_000)
    assert len(raw) == STATS_SIZE == 24
    assert unpack_stats(raw) == (30, 2, 1500, 4000, 12000, 2_000_000)
    assert unpack_stats(pack_stats(-1, -1, -1, -1, -1, -1)) == (0, 0, 0, 0, 0, 0)


def test_unpack_stats_rejects_short_payload():
    try:
        unpack_stats(b"\x00" * (STATS_SIZE - 1))
        raise AssertionError("short stats payload must fail")
    except ProtocolError:
        pass


def test_host_queues_bitrate_request_from_feedback():
    h = _host()
    try:
        h._on_feedback(pack_stats(30, 0, 1200, 3000, 15000, 2_000_000))
        assert h.feedback_packets == 1
        fb = h.client_feedback
        assert fb["frames_received"] == 30
        assert fb["frames_lost"] == 0
        assert abs(fb["jitter_ms"] - 1.2) < 1e-9
        assert abs(fb["decode_ms"] - 3.0) < 1e-9
        assert abs(fb["rtt_ms"] - 15.0) < 1e-9
        assert fb["requested_bitrate"] == 2_000_000
        assert h._pending_bitrate == 2_000_000
    finally:
        h.stop()


def test_host_ignores_small_bitrate_change():
    h = _host()
    try:
        h._on_feedback(pack_stats(30, 0, 0, 0, 0, 1_050_000))
        assert h._pending_bitrate is None  # 5 % change is inside the band
        h._on_feedback(pack_stats(30, 0, 0, 0, 0, 1_100_000))
        assert h._pending_bitrate == 1_100_000  # 10 % change is applied
    finally:
        h.stop()


def test_host_clamps_bitrate_request():
    h = _host()
    try:
        h._on_feedback(pack_stats(10, 1, 0, 0, 0, 99_000_000))
        assert h.client_feedback["requested_bitrate"] == STATS_BITRATE_MAX
        assert h._pending_bitrate == STATS_BITRATE_MAX
        h._pending_bitrate = None
        h._on_feedback(pack_stats(10, 1, 0, 0, 0, 0))
        assert h.client_feedback["requested_bitrate"] == 0  # 0 = no request
        assert h._pending_bitrate is None
    finally:
        h.stop()


def test_phone_sends_feedback_and_host_applies_bitrate():
    h = _host()
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        assert c.caps is not None and c.caps[0] & CAP_FEEDBACK
        c.set_quality(30, 2_000_000)
        c.run(duration_s=1.2, send_inputs=False, ping_every_s=0.2)
        assert c.feedback_sent >= 2
        assert h.feedback_packets >= 1
        assert h.client_feedback is not None
        assert h.client_feedback["requested_bitrate"] == 2_000_000
        deadline = time.monotonic() + 2.0
        while h._bitrate != 2_000_000 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert h._bitrate == 2_000_000
    finally:
        if c is not None:
            c.close()
        h.stop()


def test_phone_skips_feedback_when_host_has_no_cap():
    h = _host()
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        c.caps = None  # behave like a session with an old host
        c._fb_last_ns = 0
        c.poll(0.05)
        assert c.feedback_sent == 0
    finally:
        if c is not None:
            c.close()
        h.stop()


def test_host_follows_six_percent_bitrate_change():
    h = _host(1_000_000)
    try:
        h._on_feedback(pack_stats(30, 0, 0, 0, 0, 950_000))
        assert h._pending_bitrate is None  # 5 % is inside the band
        h._on_feedback(pack_stats(30, 0, 0, 0, 0, 940_000))
        assert h._pending_bitrate == 940_000  # 6 % is applied
    finally:
        h.stop()


def test_host_lowers_bitrate_on_high_delay_once():
    h = _host(1_000_000)
    try:
        # jitter_us = 50 ms -> above DELAY_HIGH_MS, no request from the phone
        h._on_feedback(pack_stats(30, 0, 50_000, 0, 0, 0))
        assert h._pending_bitrate == 750_000
        h._pending_bitrate = None
        h._on_feedback(pack_stats(30, 0, 50_000, 0, 0, 0))
        assert h._pending_bitrate is None  # no second step while delay stays high
        h._on_feedback(pack_stats(30, 0, 10_000, 0, 0, 0))  # delay is low again
        h._on_feedback(pack_stats(30, 0, 50_000, 0, 0, 0))
        assert h._pending_bitrate == 750_000
    finally:
        h.stop()
