"""Audio streaming (#137): protocol payloads, capability gating and host capture."""
from __future__ import annotations

import struct
import time

import av
import numpy as np
import pytest

import remotecontrol.client as client_mod
from remotecontrol.audio import AUDIO_FRAME_BYTES, AUDIO_SAMPLES
from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import RecordingInjector
from remotecontrol.protocol import (
    AUDIO_BITRATE_DEFAULT_KBPS,
    AUDIO_BITRATE_MAX_KBPS,
    AUDIO_BITRATE_MIN_KBPS,
    AUDIO_FLAG_SILENCE,
    AUDIO_FLAG_STEREO,
    AUDIO_REASON_NO_CAPTURE,
    AUDIO_REASON_NOT_SUPPORTED,
    AUDIO_REASON_OK,
    AUDIO_STATE_OFF,
    AUDIO_STATE_ON,
    AUDIO_STATE_UNAVAILABLE,
    CAP_AUDIO,
    CAP_FEEDBACK,
    T_AUDIO_CONFIG,
    ProtocolError,
    negotiate_caps,
    pack_audio,
    pack_audio_config,
    pack_audio_state,
    pack_caps,
    unpack_audio,
    unpack_audio_config,
    unpack_audio_state,
)


def test_audio_payload_roundtrip():
    opus = b"\xf8\xff\xfe\x01"
    raw = pack_audio(7, 123456789, AUDIO_FLAG_STEREO | AUDIO_FLAG_SILENCE, 4, opus)
    assert len(raw) == 15 + 4
    assert unpack_audio(raw) == (
        7,
        123456789,
        AUDIO_FLAG_STEREO | AUDIO_FLAG_SILENCE,
        opus,
    )


def test_audio_bad_payloads_rejected():
    with pytest.raises(ProtocolError):
        unpack_audio(b"short")
    bad = pack_audio(1, 2, 0, 2, b"ab")[:-1]
    with pytest.raises(ProtocolError):
        unpack_audio(bad)
    with pytest.raises(ValueError):
        pack_audio(1, 2, 0, 3, b"ab")


def test_audio_state_roundtrip_and_bad_state():
    for state in (AUDIO_STATE_OFF, AUDIO_STATE_ON, AUDIO_STATE_UNAVAILABLE):
        raw = pack_audio_state(state, AUDIO_REASON_OK)
        assert unpack_audio_state(raw) == (state, AUDIO_REASON_OK)
    assert unpack_audio_state(
        pack_audio_state(AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NO_CAPTURE)
    ) == (AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NO_CAPTURE)
    with pytest.raises(ValueError):
        pack_audio_state(3)
    with pytest.raises(ProtocolError):
        unpack_audio_state(b"\x01")


def test_audio_config_clamps_bitrate_and_is_stereo():
    assert unpack_audio_config(pack_audio_config(AUDIO_BITRATE_DEFAULT_KBPS)) == (
        AUDIO_BITRATE_DEFAULT_KBPS,
        2,
        0,
    )
    assert unpack_audio_config(pack_audio_config(1))[0] == AUDIO_BITRATE_MIN_KBPS
    assert unpack_audio_config(pack_audio_config(999))[0] == AUDIO_BITRATE_MAX_KBPS
    assert unpack_audio_config(pack_audio_config(96, channels=1))[1] == 2
    with pytest.raises(ProtocolError):
        unpack_audio_config(b"\x00\x00\x02")


def test_audio_capability_gates_audio():
    # Audio is off when either side does not list CAP_AUDIO.
    assert negotiate_caps(
        (CAP_FEEDBACK | CAP_AUDIO, (1,)), CAP_FEEDBACK, (1,)
    ) == (CAP_FEEDBACK, (1,))
    assert negotiate_caps(
        (CAP_FEEDBACK, (1,)), CAP_FEEDBACK | CAP_AUDIO, (1,)
    ) == (CAP_FEEDBACK, (1,))
    assert negotiate_caps(
        (CAP_FEEDBACK | CAP_AUDIO, (1,)), CAP_FEEDBACK | CAP_AUDIO, (1,)
    ) == (CAP_FEEDBACK | CAP_AUDIO, (1,))
    # An old phone (no capability block) gets no capabilities, so no audio.
    assert negotiate_caps(None, CAP_FEEDBACK | CAP_AUDIO, (1,)) is None
    raw = pack_caps(CAP_AUDIO)
    assert raw[1] == CAP_AUDIO


# -- host capture and encode (#137) -------------------------------------------


class FakeCapture:
    """Loopback capture fake: emits one quiet 440 Hz stereo frame per 20 ms."""

    def __init__(self):
        self.frames = 0
        self.closed = False

    def read(self) -> bytes:
        time.sleep(0.02)
        self.frames += 1
        t = np.arange(AUDIO_SAMPLES, dtype=np.float32) / 48000.0
        left = (np.sin(2.0 * np.pi * 440.0 * t) * 8000).astype("<i2")
        pcm = np.repeat(left, 2).astype("<i2").tobytes()
        assert len(pcm) == AUDIO_FRAME_BYTES
        return pcm

    def close(self) -> None:
        self.closed = True


def _audio_host(audio: str = "auto", capture=None) -> Host:
    h = Host(HostConfig(
        port=0, width=320, height=180, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264", lan_beacon=False,
        audio=audio, audio_capture=capture,
    ))
    h.injector = RecordingInjector()
    return h


def _poll(client, seconds: float) -> None:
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


def _decode_opus(packet: bytes) -> list:
    ctx = av.CodecContext.create("libopus", "r")
    ctx.sample_rate = 48000
    ctx.layout = "stereo"
    ctx.format = "s16"
    return list(ctx.decode(av.Packet(packet)))


def _connect(h: Host) -> PhoneClient:
    c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
    assert c.connect(3.0)
    return c


def test_host_audio_is_off_by_default():
    h = _audio_host(capture=FakeCapture())
    try:
        h.start()
        c = _connect(h)
        try:
            _poll(c, 0.4)
            assert c.caps is not None and c.caps[0] & CAP_AUDIO
            assert c.audio_state is None
            assert c.audio_packets == 0
            assert h.stats_snapshot()["audio_active"] is False
            # Video still flows without audio.
            assert c.stats.frames_received >= 1
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_host_audio_start_streams_opus_and_stops():
    cap = FakeCapture()
    h = _audio_host(capture=cap)
    try:
        h.start()
        c = _connect(h)
        try:
            c.send_audio_config(64)
            c.send_audio_state(AUDIO_STATE_ON)
            assert _poll_until(c, lambda: c.audio_state == (AUDIO_STATE_ON, AUDIO_REASON_OK))
            assert _poll_until(c, lambda: c.audio_packets >= 3)
            seq, host_ns, flags, opus = c.last_audio
            assert seq >= 1
            assert host_ns > 0
            assert flags & AUDIO_FLAG_STEREO
            frames = _decode_opus(opus)
            assert len(frames) == 1
            assert frames[0].samples == AUDIO_SAMPLES
            assert frames[0].sample_rate == 48000
            assert h.stats_snapshot()["audio_active"] is True
            assert h.stats_snapshot()["audio_frames_sent"] >= 3
            assert c.audio_bytes > 0
            # Video keeps going while audio is on.
            assert c.stats.frames_received >= 1
            assert c.decode_errors == 0
            # Stop: the host answers OFF and sends no more audio.
            c.send_audio_state(AUDIO_STATE_OFF)
            assert _poll_until(c, lambda: c.audio_state == (AUDIO_STATE_OFF, AUDIO_REASON_OK))
            _poll(c, 0.05)
            count = c.audio_packets
            _poll(c, 0.3)
            assert c.audio_packets == count
            assert h.stats_snapshot()["audio_active"] is False
        finally:
            c.close()
    finally:
        h.stop()
    assert cap.closed is True


def test_host_audio_unavailable_keeps_video_running():
    h = _audio_host(audio="none")
    try:
        h.start()
        c = _connect(h)
        try:
            c.send_audio_state(AUDIO_STATE_ON)
            assert _poll_until(
                c,
                lambda: c.audio_state == (AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NO_CAPTURE),
            )
            assert c.audio_packets == 0
            assert h.stats_snapshot()["audio_active"] is False
            before = c.stats.frames_received
            _poll(c, 0.4)
            assert c.stats.frames_received > before
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_host_audio_needs_both_capabilities(monkeypatch):
    monkeypatch.setattr(
        client_mod, "CLIENT_CAPS_FLAGS", client_mod.CLIENT_CAPS_FLAGS & ~CAP_AUDIO
    )
    h = _audio_host(capture=FakeCapture())
    try:
        h.start()
        c = _connect(h)
        try:
            assert c.caps is not None and not (c.caps[0] & CAP_AUDIO)
            c.send_audio_state(AUDIO_STATE_ON)
            assert _poll_until(
                c,
                lambda: c.audio_state == (AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NOT_SUPPORTED),
            )
            _poll(c, 0.2)
            assert c.audio_packets == 0
            assert h.stats_snapshot()["audio_active"] is False
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


def test_host_audio_pauses_while_phone_is_idle():
    h = _audio_host(capture=FakeCapture())
    try:
        h.start()
        c = _connect(h)
        try:
            c.send_audio_state(AUDIO_STATE_ON)
            assert _poll_until(c, lambda: c.audio_packets >= 2)
            c.send_idle(True)
            assert _poll_until(c, lambda: h.stats_snapshot()["client_idle"] is True)
            _poll(c, 0.1)
            count = c.audio_packets
            _poll(c, 0.35)
            assert c.audio_packets == count
            # Input clears idle and audio resumes.
            from remotecontrol.inputs import InputEvent
            c.send_input(InputEvent.mouse_move(1000, 2000))
            assert _poll_until(c, lambda: c.audio_packets > count)
        finally:
            c.close()
    finally:
        h.stop()


def test_host_audio_config_clamps_bitrate_and_keeps_stereo():
    h = _audio_host(capture=FakeCapture())
    try:
        h.start()
        c = _connect(h)
        try:
            c.send_audio_state(AUDIO_STATE_ON)
            assert _poll_until(c, lambda: c.audio_packets >= 1)
            # Raw values from a phone: high, low and a non-stereo request.
            c.sock.sendto(
                c.c2h.seal(T_AUDIO_CONFIG, struct.pack("<HBB", 999, 2, 0)), c.host_addr
            )
            assert _poll_until(
                c, lambda: h.stats_snapshot()["audio_bitrate_kbps"] == AUDIO_BITRATE_MAX_KBPS
            )
            assert _poll_until(c, lambda: c.audio_packets >= 3)
            c.sock.sendto(
                c.c2h.seal(T_AUDIO_CONFIG, struct.pack("<HBB", 1, 2, 0)), c.host_addr
            )
            assert _poll_until(
                c, lambda: h.stats_snapshot()["audio_bitrate_kbps"] == AUDIO_BITRATE_MIN_KBPS
            )
            c.sock.sendto(
                c.c2h.seal(T_AUDIO_CONFIG, struct.pack("<HBB", 96, 1, 0)), c.host_addr
            )
            _poll(c, 0.2)
            # Stereo only: the 1-channel request is ignored.
            assert h.stats_snapshot()["audio_bitrate_kbps"] == AUDIO_BITRATE_MIN_KBPS
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()
