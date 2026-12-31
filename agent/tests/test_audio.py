"""Audio streaming protocol (#137): payloads, clamping and capability gating."""
from __future__ import annotations

import pytest

from remotecontrol.protocol import (
    AUDIO_BITRATE_DEFAULT_KBPS,
    AUDIO_BITRATE_MAX_KBPS,
    AUDIO_BITRATE_MIN_KBPS,
    AUDIO_FLAG_SILENCE,
    AUDIO_FLAG_STEREO,
    AUDIO_REASON_NO_CAPTURE,
    AUDIO_REASON_OK,
    AUDIO_STATE_OFF,
    AUDIO_STATE_ON,
    AUDIO_STATE_UNAVAILABLE,
    CAP_AUDIO,
    CAP_FEEDBACK,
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
