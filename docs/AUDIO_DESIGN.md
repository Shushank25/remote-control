# Audio streaming design

Status: protocol packets, vectors, host capture and Opus encode, and Android
MediaCodec decode with `AudioTrack` playback are in place (#137). Real phone
playback, mute and session-end stop were checked on a Xiaomi Mi A1 (Android 13)
on 2026-12-31; see `docs/TESTING.md`. Not checked: audio/video sync within
100 ms, Bluetooth route, and the sound heard by ear.

## Goal

Send laptop audio to the phone in the same encrypted UDP session as video.
Video must keep working when audio is off or unsupported. Old builds must
keep the current video-only behaviour.

## Capability and negotiation

Use the existing reserved flag `CAP_AUDIO` (`0x04`) in the `HELLO` and
`HELLO_ACK` capability block. Audio starts only when both sides list the
flag. The phone can turn audio on or off at runtime. The default is off so
old hosts and costly mobile links are safe.

## Capture source

- Windows first: WASAPI loopback of the default playback device. This needs
  no virtual cable.
- Linux later: PulseAudio/PipeWire monitor source.
- If capture cannot start, the host keeps video running and sends
  `AUDIO_STATE(status=unavailable)`. The phone shows "Audio not available".
- Capture rate: 48 kHz, stereo, 16-bit input. Work off the network thread.

## Codec and format

- Opus at 48 kHz, stereo, 20 ms frames (960 samples per channel).
- Bitrates: 32 kbps (voice/low), 64 kbps (default), 96 kbps (music).
- One encoder instance per session. Encoder choice comes from an allowlist
  in the host config, not from the phone.
- No audio when the session is idle (`T_IDLE(1)`); resume on input.

## Packets and wire format

All audio packets are encrypted with the session key and use the existing
20-byte header. New packet types:

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x28 | `AUDIO` | host -> phone | `<u32 seq, u64 host_ns, u8 flags, u16 frame_size, bytes opus>` |
| 0x29 | `AUDIO_STATE` | phone <-> host | `<u8 state, u8 reason>`: state 0 off, 1 on, 2 unavailable |
| 0x2A | `AUDIO_CONFIG` | phone -> host | `<u16 bitrate_kbps, u8 channels, u8 reserved>` |

- `seq` is per audio frame and helps detect loss and reordering.
- `host_ns` is the host monotonic clock at capture start, the same clock as
  video `capture_ns`, so the phone can align audio and video.
- `flags` bit 0 = stereo, bit 1 = silence. Silence frames may be sent during
  pauses.
- Maximum audio payload is one Opus 20 ms frame, far below the 1200-byte MTU.
  No fragmentation is needed.
- Audio is sent as a datagram when the Opus frame is ready. It is not resent.
  A lost frame is replaced by a short fade so the listener does not hear a
  click.

## Sync with video

- The phone keeps a small jitter buffer of 3 to 5 Opus frames (60 to 100 ms).
- Video has its own decode delay. The phone uses `host_ns` and the existing
  `PING` clock offset to map audio time to phone time.
- The target is audio starting within 80 ms of the video frame with the
  nearest `capture_ns`. If video is late, drop late audio frames instead of
  delaying video.
- Audio never blocks video. If the jitter buffer is empty or the link is
  bad, audio pauses and resumes without touching video.

## Android playback

- Use the platform `AudioTrack` in streaming mode, low-latency flag where
  the device supports it. No new library.
- Decode Opus with the platform codec only if the phone lists it. If the
  phone has no Opus decoder, the host answers `AUDIO_STATE(unavailable)`.
- Route to the phone speaker or Bluetooth headset like other media. Respect
  phone volume and mute keys.
- Pause and stop playback in `SessionActivity` when the session ends or the
  app goes to the background with the session stopped.
- Panel control: `Sound: On/Off` in the Security or display area, plus a
  clear text state. Never show sound state with color alone.

## Limits and safety

- Audio is only sent inside the authenticated session. No new port.
- Default audio off. The phone asks first with `AUDIO_STATE(1)` and
  `AUDIO_CONFIG`.
- `AUDIO_CONFIG` values are clamped to 16..128 kbps and stereo only.
- Never log audio bytes. Never record audio to disk.
- No microphone path in this design. That is a separate issue (#263).

## Tests

- Protocol vectors for `AUDIO`, `AUDIO_STATE`, `AUDIO_CONFIG` in Python,
  Kotlin and `ProtocolVectorsTest`.
- Python tests: capability gating, start/stop, unavailable capture, idle
  pause, bitrate clamp, no video regression.
- Android JVM tests: payload pack/unpack, jitter buffer bounds, clock map.
- Real phone check: audio sync within 100 ms, mute, session end, Bluetooth
  route. Record the result in `docs/TESTING.md`.

## Rollout

1. Protocol and vectors behind `CAP_AUDIO` (off by default).
2. Windows host capture and Opus encode, Python tests only.
3. Android decode/play/sync and panel control.
4. Docs, CHANGELOG and release note.
