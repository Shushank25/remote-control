# Design: forward secrecy and PAKE for pairing

Status: **design only, not implemented.** No code and no wire change yet.
Comes from `docs/IDEAS.md` item B18 and issue #32. The pairing flow, the
wire protocol and the host process stay as they are until a later issue
implements this design.

## Summary

Pairing uses one long-lived token. The token is stretched with PBKDF2 into a
master key, and every session key comes from that master key. Two problems
follow:

- **No forward secrecy.** If the token leaks later, or a short custom code
  is brute-forced offline, every past session can be decrypted.
- **No PAKE.** A short custom code can be tested offline against a
  captured handshake, because the handshake authenticates with keys derived
  from the code.

This note proposes forward secrecy through an ephemeral X25519 exchange and
authentication of that exchange through a PAKE, so the code is never sent and
cannot be tested offline. The change must keep working with phones and hosts
that still use the current token.

## Threat model

- **Network attacker.** Records traffic. Later learns the code and tries to
  decrypt the recorded traffic.
- **Offline attacker.** Captures a handshake and tries candidate codes,
  checking which one opens the packet.
- **Device theft.** Reads `pairing.json` or the saved pairing store and
  wants past sessions, not just new ones.
- **On-path attacker during first pairing.** Out of scope: the first pairing
  needs an out-of-band code (typed or scanned). There is no trust anchor
  before that.
- **Replay and tampering.** Already handled by the AEAD, the replay window
  and rate limiting. This design keeps those.

## Goals

- **Forward secrecy for session traffic.** Compromise of the long-term code
  must not expose past session keys.
- **PAKE.** The code must not be sent on the wire, and a captured
  handshake must not allow an offline test of candidate codes.
- **Keep current properties.** AEAD, per-direction keys, replay window, rate
  limit and relay room binding stay.
- **Backward compatibility.** Old phones and old hosts keep working with the
  current token path.
- **No UX change.** Pairing still uses the code and host id shown by the
  host, or the QR code.

## Non-goals

- Implementing the chosen PAKE.
- Changing the current pairing flow or its user steps.
- Per-device identity or revocation of one phone (separate idea: fingerprint
  lock on app open).
- Post-quantum security.
- Replacing the relay room binding scheme.

## How pairing works today

1. The host shows a code (128-bit token by default, or a short custom code)
   and a host id (8 random bytes).
2. Both sides derive `master = PBKDF2(code, "rc-proto-v1|" + host_id)`,
   600,000 rounds, 32 bytes.
3. The phone picks a random session id and derives two keys with HKDF
   (`rc-v1-dir-0`, `rc-v1-dir-1`).
4. `HELLO` is encrypted with the client->host key; a valid tag means the
   code matches.
5. All later packets use those keys. The same master key is reused for every
   session until the code rotates.

Because the session keys come only from the master key, anyone who later
learns the code (or brute-forces a short one) can recompute every past
session key from the recorded session id.

## Forward secrecy

Add an ephemeral X25519 key pair on each side for every session:

- The phone generates an ephemeral X25519 key pair and sends its public key
  in `HELLO`.
- The host generates its own ephemeral X25519 key pair and sends its public
  key in `HELLO_ACK`.
- Both sides compute the X25519 shared secret and mix it into the session
  keys.

With this, the session keys depend on a secret that exists only for that
session and is deleted after it. Learning the long-term code later does not
reveal past session keys.

The ephemeral keys are not authenticated by themselves; an attacker who can
replace them in flight could run a man-in-the-middle. The PAKE (below)
authenticates the exchange so this cannot happen without knowing the code.

## PAKE options

Three two-message, password-authenticated key exchanges were considered.

### Option 1: SPAKE2 (RFC 9382)

- Symmetric: both sides use the same password.
- Works over any prime-order group.
- Well reviewed; used in production (Matter commissioning uses SPAKE2+).
- Needs a prime-order group, so on X25519 it needs Ristretto255 or a
  switch to P-256.

### Option 2: CPace (RFC 9496)

- Symmetric: both sides use the same password.
- Designed to run directly over X25519, including its cofactor.
- Two messages, simple state machine.
- Newer and less widely deployed than SPAKE2.

### Option 3: OPAQUE (draft-irtf-cfrg-opaque)

- Asymmetric: the server stores an envelope, not the password.
- Stronger model: a server breach does not expose passwords.
- More complex: needs a registration step and per-user records on the host.
- Overkill here: both sides already share the code out of band, and the
  host already stores the code in `pairing.json`.

## Pick: CPace

CPace is the pick:

- It runs directly over X25519, so it reuses the same curve needed for
  forward secrecy. No extra group or Ristretto conversion.
- It is symmetric, which matches this project: phone and laptop are peers
  that both know the code. There is no separate server account to register.
- It is two messages, so it fits the existing `HELLO` / `HELLO_ACK`
  exchange without a new round trip.
- It provides mutual authentication and (weak) forward secrecy.

SPAKE2 is the fallback if CPace proves hard to implement on Android,
because it is more mature. OPAQUE is out of scope: it needs a registration
step and per-user records that this project does not have.

## Proposed design (high level)

No code is written yet. The design keeps the current `HELLO` / `HELLO_ACK`
shape and adds the PAKE inside it:

1. The phone generates an ephemeral X25519 key pair and a CPace message
   from the code and host id, and sends both in `HELLO` (capability-gated).
2. If PAKE is supported, the host generates its own ephemeral key pair and
   CPace message, computes the shared secret, and replies in `HELLO_ACK`.
3. Both sides derive the session keys from the CPace shared secret (not
   from the PBKDF2 master key), plus the session id and direction, using
   HKDF.
4. The current PBKDF2 master key is no longer used for session keys when
   PAKE is active. It may still be used for relay room binding and wake
   keys, or those can be derived from the code directly; this is an open
   question.

The capability flag approach mirrors the existing capability block in the
handshake, so old peers fall back automatically.

## Backward compatibility

- A new capability flag is added (for example `0x20` PAKE / forward
  secrecy) in the existing capability block.
- If either side does not advertise the flag, both sides use the current
  PBKDF2 path. No wire breakage: the handshake already handles missing
  capability blocks.
- An old phone against a new host, or a new phone against an old host,
  gets the current behaviour.
- `pairing.json` and the saved pairing store do not change format; the code
  and host id stay the same.

## Rotation and revocation

- **Code rotation.** `pairing --rotate` already creates a new code. A
  rotation also resets the forward-secrecy boundary: new sessions use the
  new code, and old recorded traffic stays protected by the old ephemeral
  secrets.
- **Revocation of one phone.** Not supported today and not added by this
  design. Revoking one phone means rotating the code, which revokes all
  phones. Per-device revocation needs per-device identity first.
- **Ephemeral key lifetime.** The X25519 private key is generated per
  session and discarded when the session ends. It is never stored.
- **Relay and wake.** Relay room binding and wake keys currently come from
  the master key. Under this design they can stay on the PBKDF2 path for
  compatibility, or move to a code-derived key. Keeping them on the PBKDF2
  path is simpler and avoids changing the relay and wake protocols. This is
  an open question.

## Protocol changes (future, not now)

When implemented, these changes are expected:

- New capability flag for PAKE / forward secrecy in the handshake
  capability block.
- `HELLO` and `HELLO_ACK` carry the CPace messages and X25519 public keys
  when the flag is set. Sizes to be fixed at implementation time.
- Session key derivation changes when PAKE is active.
- `docs/PROTOCOL.md`, `docs/protocol_vectors.json` and the Android parity
  tests updated, and `tools/gen_vectors.py` producing the new vectors.
- `docs/ARCHITECTURE.md` and the README known-limits line updated to drop
  "no forward secrecy and no PAKE".

## Tests needed (future, not now)

- Unit tests for CPace over X25519: shared secret agreement, wrong code
  rejection, tampered message rejection.
- Handshake tests: new phone + new host uses PAKE; old phone or old host
  falls back to PBKDF2; mixed versions work.
- Forward secrecy test: record a session, rotate the code, confirm the
  recorded traffic cannot be opened with the new code.
- PAKE test: a captured handshake cannot be opened with a guessed wrong
  code (no offline oracle).
- Parity tests: Python and Kotlin agree on CPace and on session key bytes
  for the same inputs.
- Existing replay, rate limit and relay room binding tests stay green.

## Open questions

- Android framework support for X25519 on API 28 (the app's minimum). If
  it is missing, use P-256 with SPAKE2 instead, or bundle a small
  implementation. To be checked before implementation.
- Whether relay room binding and wake keys move to a code-derived key or
  stay on PBKDF2.
- Whether to show which path (PAKE vs PBKDF2) was used in the app stats
  and host log. Likely yes, for debugging.
