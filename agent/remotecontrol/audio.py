"""Host audio capture and Opus encode (#137).

Windows first: WASAPI loopback of the default playback device through the
`soundcard` package. No virtual cable is needed. The capture and the encoder
run in their own host thread, never on the network thread.

Format: 48 kHz, stereo, 20 ms frames (960 samples per channel), 16-bit PCM
input and one Opus packet per frame.
"""
from __future__ import annotations

import threading

import av
import numpy as np

from .protocol import AUDIO_BITRATE_DEFAULT_KBPS

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_FRAME_MS = 20
AUDIO_SAMPLES = AUDIO_SAMPLE_RATE * AUDIO_FRAME_MS // 1000  # 960
AUDIO_FRAME_BYTES = AUDIO_SAMPLES * AUDIO_CHANNELS * 2  # 3840 bytes of s16le
# Encoder allowlist for the host config. The phone never picks the encoder.
AUDIO_ENCODERS = ("libopus",)


class AudioCaptureError(Exception):
    """Audio capture could not start or stopped working."""


class AudioEncodeError(Exception):
    """The Opus encoder could not start or encode a frame."""


class LoopbackCapture:
    """WASAPI loopback of the default playback device (48 kHz stereo s16le)."""

    def __init__(self) -> None:
        try:
            import soundcard as sc
            speaker = sc.default_speaker()
            if speaker is None:
                raise AudioCaptureError("no playback device")
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            self._rec = mic.recorder(
                samplerate=AUDIO_SAMPLE_RATE,
                channels=AUDIO_CHANNELS,
                blocksize=AUDIO_SAMPLES,
            )
            self._rec.__enter__()
        except AudioCaptureError:
            raise
        except Exception as exc:
            raise AudioCaptureError(f"audio capture failed: {exc}") from exc

    def read(self) -> bytes:
        """Return one 20 ms frame of stereo s16le PCM."""
        try:
            data = self._rec.record(numframes=AUDIO_SAMPLES)
        except Exception as exc:
            raise AudioCaptureError(f"audio capture read failed: {exc}") from exc
        arr = np.clip(data, -1.0, 1.0) * 32767.0
        return arr.astype("<i2").tobytes()

    def close(self) -> None:
        try:
            self._rec.__exit__(None, None, None)
        except Exception:
            pass


def create_audio_capture() -> LoopbackCapture:
    """Open the default loopback capture device."""
    return LoopbackCapture()


class OpusEncoder:
    """One Opus encoder (48 kHz stereo, 20 ms frames)."""

    def __init__(self, bitrate_kbps: int = AUDIO_BITRATE_DEFAULT_KBPS,
                 codec: str = "libopus") -> None:
        if codec not in AUDIO_ENCODERS:
            raise AudioEncodeError(f"unknown audio encoder {codec!r}")
        self.codec_name = codec
        self.bitrate_kbps = int(bitrate_kbps)
        self._lock = threading.Lock()
        try:
            ctx = av.CodecContext.create("libopus", "w")
            ctx.sample_rate = AUDIO_SAMPLE_RATE
            ctx.layout = "stereo"
            ctx.format = "s16"
            ctx.bit_rate = self.bitrate_kbps * 1000
            ctx.options = {"application": "audio", "vbr": "off"}
        except Exception as exc:
            raise AudioEncodeError(f"audio encoder failed: {exc}") from exc
        self._ctx = ctx

    def encode(self, pcm: bytes) -> bytes:
        """Encode one 20 ms s16le stereo frame into one Opus packet."""
        if len(pcm) != AUDIO_FRAME_BYTES:
            raise AudioEncodeError("bad audio frame size")
        try:
            frame = av.AudioFrame(
                format="s16", layout="stereo", samples=AUDIO_SAMPLES
            )
            frame.sample_rate = AUDIO_SAMPLE_RATE
            frame.planes[0].update(pcm)
            with self._lock:
                packets = self._ctx.encode(frame)
            return b"".join(bytes(p) for p in packets)
        except Exception as exc:
            raise AudioEncodeError(f"audio encode failed: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            try:
                self._ctx.close()
            except Exception:
                pass
