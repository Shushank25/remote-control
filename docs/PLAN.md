# Plan: close the feature gap with Stardesk Remote Access

Tracking issue: #253.
Checked against the GitHub issues on 2026-12-31.

## Ground rules

- One topic per PR. One issue per feature. Update `CHANGELOG.md` for code changes.
- No WebView, no new Android libraries. Follow [ANDROID_DESIGN.md](ANDROID_DESIGN.md).
- Old builds must keep working. Every wire change sits behind a capability flag.
- A wire change needs `docs/PROTOCOL.md`, `docs/protocol_vectors.json`,
  `agent/tools/gen_vectors.py` and `ProtocolVectorsTest.kt`.
- Checks before every push: Python tests, `scripts/check_testing_counts.py`,
  `scripts/check_doc_links.py`, Android `./gradlew testDebugUnitTest assembleDebug`.
- Ask before merge, before a push to a protected branch, and before a release.

## Issue map

### Reused as a design step
- #137 Design doc: audio streaming. First step of Phase 3.
- #138 Design doc: file transfer. First step of Phase 4.
- #58 Pairing approval. Security step before Phase 4.

### Overlap, handled in the same PR
- #172 Overflow menu for the session control bar. Covered by the session panel
  in #254. The panel PR closes both #172 and #254.

### Closed after the merged fix was checked on `main`
- #177, #182, #183, #188, #194. Merged PRs #241, #239, #238, #237 and #240
  did the work.

### Design backlog, not duplicates
- #200 quality indicator, #199 color-safe colors, #196 main screen error state,
  #195 pair flow screens, #193 disable or dim actions, #189 first-run tour,
  #185 empty states, #184 hide the soft keyboard on touch, #187 TalkBack,
  #176 onboarding, #174 tablets, #175 edge-to-edge.
- Use #193 and #199 as rules in Phase 1 UI work.

### Independent backlog
- #129 view-only mode (optional Phase 1 extra), #128 single client flag,
  #127 clipboard retry, #130 relay expiry, #95 Linux private mode, #9 wake
  checks, #121 old-session test, #30 emulator CI, #29 Windows service (PR #242
  open), #90 Android 15, #91 encoder timing, #122 setup script check,
  #133 macOS notes, #144 main screenshot.
- PAKE and forward secrecy: see [ROADMAP.md](ROADMAP.md) and
  [PAKE_DESIGN.md](PAKE_DESIGN.md). Add one implementation issue when Phase 6
  starts.

## Phases in order

### Phase 1: Use the messages we already have (mostly Android)
1. #254 Session rail and panel sheet: Panel, Keyboard, Shortcuts, Windows.
   Show desktop (Win+D), Windows (Alt+Tab), Full screen, stats and the moved
   overflow controls. Closes #172.
2. #255 Display page: monitors list, quality presets, frame rate choice
   (existing `QUALITY` message), scale (existing zoom), private mode row.
3. #256 Windows shortcuts grid. First prove the Windows injector sends the
   combos. Fix the injector in a small PR if needed.
4. #257 Keyboard sheet: Text, Shortcuts and PC Keyboard tabs.
5. #261 Optional: mini window mode.
6. #129 Optional: view-only mode.

### Phase 2: Small host changes
7. #258 Auto-lock the laptop after a session ends.
8. #259 Capture resolution list: Native, 1080p and 720p.
9. #260 Mute host button. First step sends the media mute key.

### Phase 3: Audio (behind `CAP_AUDIO`)
1. Finish the design doc in #137.
2. Protocol: format, packets, start and stop, mute, sample rate, codec.
3. Agent: Windows audio capture and encode with tests.
4. Android: decode, play, sync, panel toggle and mute.
5. Docs and CHANGELOG.

### Phase 4: File transfer (behind `CAP_FILE_TRANSFER`)
1. Finish the design doc in #138.
2. Pairing approval (#58) as a security step.
3. Protocol: list, get, put, chunk, ack, cancel, size limit and path rules.
4. Agent: save folder, safe names, limits and tests.
5. Android: file picker, progress, cancel and retry. Never auto-run files.

### Phase 5: Input and display extras
- #262 Touch and cursor mode, tablet touch mode, show mouse buttons, virtual mouse.
- #263 External keyboard, mouse and gamepad. Microphone after audio.
- Capture scaling beyond presets; auto unlock host and anti-occlusion only after
  a design and security review.

### Phase 6: Product extras and roadmap
- #264 Quick Launch and Terminal with an allowlist and a clear warning.
- #265 Saved laptop card status and online state.
- Relay and NAT hole punching. PAKE forward secrecy from [ROADMAP.md](ROADMAP.md).

## PR workflow

1. Comment on the issue. Start a branch from fresh `main`.
2. One topic. Update `CHANGELOG.md` and the affected docs.
3. Run all checks. Fix failures; do not weaken tests.
4. Push the branch and open a PR with what, why, tests and `Closes #N` or `Refs #N`.
5. Wait for both CI checks to pass.
6. Ask the user before merge. Use a merge commit. Follow the thank-you rule in `AGENTS.md`.
7. Sync `main`, delete the branch, and update the progress list below.

## Progress

- [x] Step 0: sync repos, create issues, close stale issues
- [ ] Phase 1: #254 session panel
- [ ] Phase 1: #255 display page
- [ ] Phase 1: #256 shortcuts grid
- [ ] Phase 1: #257 keyboard sheet
- [ ] Phase 1: #261 mini window mode (optional)
- [ ] Phase 1: #129 view-only mode (optional)
- [ ] Phase 2: #258 auto-lock after session
- [ ] Phase 2: #259 capture resolution list
- [ ] Phase 2: #260 mute host button
- [ ] Phase 3: audio (#137) — protocol, host capture/encode and Android playback done; real phone audio playback, mute and session-end stop checked (sync and Bluetooth route still open)
- [ ] Phase 4: file transfer (#138)
- [ ] Phase 5: input modes (#262) and external devices (#263)
- [ ] Phase 6: quick launch (#264), saved-card state (#265), relay and PAKE
