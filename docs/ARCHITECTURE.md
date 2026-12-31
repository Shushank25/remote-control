# Architecture

## Parts

```
+---------------------------- LAPTOP (agent) ----------------------------+
| capture thread   : screen -> BGR frame                                  |
| encode (same thread): libx264 now, NVENC/QuickTime/AMF later            |
| video loop       : paced at fps, frame -> fragments -> UDP send         |
| net thread       : recv UDP -> handshake / input / ping / keyframe req  |
| input thread     : apply events to OS, echo cursor position             |
+----------------------------------+--------------------------------------+
                                   | UDP (video, input, control, all AEAD)
+----------------------------------+--------------------------------------+
|                       PHONE (reference client or app)                   |
| receive thread   : recv UDP -> reassemble -> MediaCodec/PyAV -> draw    |
| input thread     : touch/keys -> input packets, ack + resend            |
| stats            : fps, drops, e2e p50/p90/p99, decode p50/p90/p99, ping, input RTT |
+-------------------------------------------------------------------------+
```

The host is one UDP socket; a single client session at a time. Video and input share the socket but not the code path: input packets are tiny and handled immediately on the net thread, while video frames are heavy and paced.

## Laptop agent (`agent/remotecontrol`)

| Module | Role |
|---|---|
| `crypto.py` | PBKDF2, HKDF, ChaCha20-Poly1305, replay window |
| `protocol.py` | header, secure channel, frame fragmentation and reassembly, wake packet helpers and `WakeChannel` |
| `beacon.py` | LAN beacon format and parser (`RC1 ...`), laptop MAC lookup |
| `wake.py` | wake helper on UDP 47822: auth, time window, nonce cache, rate limit, host start |
| `inputs.py` | input event model, wire encoding, dedupe window |
| `capture.py` | `synthetic`, `mss` (X11/Wayland), `dxgi` (dxcam, untested) |
| `encoder.py` | `H264Encoder` (libx264, zero latency, long GOP), `H264Decoder` (PyAV, for the reference client) |
| `audio.py` | host audio: WASAPI loopback capture (`soundcard`, Windows) and Opus encode (PyAV libopus, 48 kHz stereo 20 ms) |
| `injector.py` | `RecordingInjector`, `WinSendInput` (ctypes, untested at runtime), `X11Xdotool` (untested) |
| `host.py` | threads, handshake, video loop, audio loop, input handling, cursor echo |
| `client.py` | reference phone: handshake, reassembly, decode, input acks/resends, stats |
| `relay.py` | rendezvous + fallback forwarding, relay control message helpers |
| `stats.py` | percentile summaries |
| `adaptive.py` | client-side quality steps: one step down on loss or high RTT, one step up on recovery |
| `window.py` | desktop host window (pywebview + Edge WebView2): state payload, close-to-tray, bridge actions |
| `webui.py` | page markup and script for the host window (D1 to D5) |
| `webicons.py` | inline SVG icon shapes used by the host window |
| `tray.py` | Windows tray icon and menu (`Shell_NotifyIcon`): state, pause/resume, open log, restart, stop |
| `__main__.py` | CLI: `host`, `client`, `relay`, `helper`, `pairing` |
| `bench/` | `latency_bench.py` (loopback), `interprocess_demo.py` (two real processes) |

### Threads and queues

- **video loop**: fixed-rate deadlines (`capture_fps_timer`). For each tick: compare the grabbed frame with the last encoded frame, encode only when the screen changed (one call, one packet), fragment, then send with the pacer: a multi-datagram frame is spread over at most 25 % of one frame period, so a burst does not fill the router queue. No frame queue at all: if the loop falls behind, it re-syncs the clock instead of bursting. The only buffering is the network itself.
- **change detection and adaptive frame rate:** the video loop keeps a copy of the last encoded frame (`Host._last_frame`). A grabbed frame that is identical is not encoded or sent; the counter `frames_unchanged` goes up. The phone keeps the last decoded picture on screen, so the stream runs at the rate of screen change, not at the fixed fps. A forced keyframe (session start, `KEYFRAME_REQ`, pause resume), a new session, and a codec, quality or monitor change clear the saved frame, so a frame goes out at once even when the screen is still. The synthetic and `mss` captures always return a new frame; `dxgi` returns the last frame when the desktop did not change, so it now costs one compare instead of an encode and a send.
- **net thread**: receives datagrams. Unknown session + `HELLO` -> handshake. Known session -> decrypt, then dispatch:
  - `INPUT` -> dedupe, `INPUT_ACK`, push to the input queue (bounded 2048; drops when full)
  - `KEYFRAME_REQ` -> set flag, the video loop forces the next frame to IDR
  - `PING` -> `PONG` with host clock
- **input thread**: pops events and invokes the injector. Keeping OS injection off the net thread stops a slow injector from delaying handshakes or acks. Cursor echo goes back from here.
- **relay thread** (only with `--relay`): sends `reg` for the room every 2 s and, while there is no session, a hole-punch packet to the phone's public address.

`Host._keyframe_wanted` is a bool guarded by a lock, so a keyframe request never blocks the video loop.

### Keyframe policy

- First frame of a session is an IDR.
- No periodic keyframes: `g = fps * 10`, `keyint_min` same, `sc_threshold=0` so scene changes do not inject big frames.
- IDR only on request: start, `KEYFRAME_REQ`, or new session.
- The encoder is CBR (`nal-hrd=cbr`), `preset=ultrafast`, `tune=zerolatency`, `max_b_frames=0`, lookahead 0.

## Phone client

### Reference client (`client.py`)

Receive loop with a 20 ms socket timeout. Reassembles, decodes, records:
- `capture -> received` (network + fragmentation only)
- `capture -> decode done` (true e2e on the same clock)
- host encode time (from meta)
- decode call time
- input RTT (send -> `INPUT_ACK`), ping RTT

Resends pending inputs every 30 ms up to 6 tries.

### Android app (`android/`)

| File | Role |
|---|---|
| `Crypto.kt` | PBKDF2, HKDF, ChaCha20-Poly1305 (JCE), replay window |
| `Protocol.kt` | header, secure channel, reassembler, input encoders, wake packet helpers and `WakeChannel` |
| `Beacon.kt` | LAN beacon parser (host id, port, hostname, MAC, helper port) |
| `WakeClient.kt` | sealed wake requests every 1 s for up to 20 s, ACK handling, WOL magic packet |
| `H264Decoder.kt` | MediaCodec AVC decoder into a `Surface`, low-latency keys, `releaseOutputBuffer(index, true)` |
| `RemoteSession.kt` | UDP handshake, receive loop, ping/clock offset, decode, input queue/resends, stats |
| `SessionActivity.kt` | `SurfaceView`, touch trackpad, key buttons, text field, stats overlay |
| `SessionKeepAliveService.kt` | foreground service (`connectedDevice`) while a session is open |
| `MainActivity.kt` | connection form, saved pairing, beacon discovery, Wake laptop button, Tailscale field, LAN fallback option |

No AndroidX, no third-party libraries: plain framework + Kotlin stdlib. One less thing to break and a small APK.

### Wake path

```text
PHONE (MainActivity + WakeClient)               LAPTOP
Wake laptop button
  derive master (PBKDF2), pick session + 16-byte nonce
  seal T_WAKE with wake key c2h ----UDP 47822----> WakeHelper
  repeat same bytes every 1 s (up to 20 s)         check time window, open, nonce cache
                                                    host not running -> start host
  <----UDP 47822---- T_WAKE_ACK (state, nonce)      host running -> RUNNING
  state RUNNING: connect (RemoteSession)
  state STARTED/STARTING: ask again every 1 s until RUNNING
  no ACK after 20 s -> optional LAN magic packet (255.255.255.255:9)
```

Wake keys are domain separated from session keys (`rc-wake-v1-dir-{0,1}`).
The helper is a separate normal-user process so a closed or crashed host can
still be started. The beacon on UDP 47821 carries the MAC and helper port as
plain LAN data.

## Latency path (measured in the sandbox)

At 1280x720@60 loopback with software encode/decode (two processes, (not included)):

| Stage | Median | p99 |
|---|---:|---:|
| Capture | ~0.9 ms avg | — |
| Capture -> encode done | 5.89 ms | 17.20 ms |
| Capture -> complete frame received | 6.45 ms | 17.62 ms |
| Capture -> decoded | 8.61 ms | 22.20 ms |

Decode call alone: 1.96 ms median. Input RTT: 0.55 ms median. So on loopback the pipeline overhead is under 10 ms at 720p60 with a software encoder, which meets the latency target. Real Wi-Fi and internet add more distance and jitter.

### Direct/relay path, adaptive quality and idle

- **Path selection:** with `--relay HOST:PORT --room CODE` the host registers
  the room every 2 s and punches toward the phone's public address while no
  session exists. The phone (reference client `relay_addr`/`room`, Android
  relay fields) joins the room, sends `HELLO` to the host's public address (or
  the typed address) for `direct_timeout_s` = 1.5 s, and falls back to sending
  the session through the relay if no `HELLO_ACK` arrives. Session datagrams
  stay end-to-end encrypted on both paths. The chosen path goes to the host
  log (`[host] path: ...`), `client.path`, and the Android stats overlay.
- **Adaptive bitrate:** the phone watches frame loss and ping RTT over 2 s
  windows and asks for the next quality step with `T_QUALITY`: down when loss
  >= 8% or RTT >= 180 ms, up when loss <= 1% and RTT <= 80 ms, at most one
  step per 6 s.
- **Idle info:** the phone sends `T_IDLE(1)` after N seconds without input
  (Android: 20 s). Video keeps going on change: change detection stops frames
  on a still screen, so a video or download still streams while the phone has
  no input. Any input or `T_IDLE(0)` clears the idle flag.
- **Change detection (adaptive frame rate):** the host encodes and sends a
  frame only when the screen differs from the last encoded frame. A still
  screen sends one frame, then only the grabs continue. A keyframe request or
  a session change still sends a frame at once.

## Failure handling

| Failure | Behavior |
|---|---|
| One video fragment lost | Frame incomplete, not delivered; next complete frame triggers gap detection -> `KEYFRAME_REQ` -> recovery on next IDR |
| Duplicate/reordered UDP packets | Crypto replay window rejects duplicates; reassembler accepts fragments in any order |
| Tampered packet / wrong code | Poly1305 tag fails, packet dropped silently |
| Input packet lost | Phone resends (new packet seq, same input seq); host dedupes; ack finally arrives |
| Decoder error | Decoder recreated, keyframe requested, counted in stats |
| Phone reconnects | New session `HELLO` replaces the old session; old packets rejected |
| Client sends `CLOSE` | Host stops its threads (used by tests and clean shutdown) |
| Direct path blocked | Phone tries direct first (default 1.5 s), then falls back to the relay; the host logs `path: relay` |
| Relay room missing | Relay sends an error; the phone keeps retrying the room while the direct path is tried first |
| Still screen | Host compares each grabbed frame with the last encoded frame; an unchanged frame is not encoded or sent, and the phone keeps the last frame on screen (`frames_unchanged` counts it). A keyframe request or session change sends a frame at once |
| Phone idle (no input for N s) | Phone sends `T_IDLE(1)`; host marks `client_idle` and keeps streaming only changes. Input or `T_IDLE(0)` clears the flag |
| Link loss or high RTT | Phone's adaptive controller steps fps and bitrate down one at a time (2 s window, 6 s cooldown) and back up on recovery, using `T_QUALITY` |

## Not in this prototype

Hardware capture/encode, video NACK, local cursor drawing and prediction, full NAT traversal beyond a simple direct try, audio, file transfer. Each is a planned next step.
