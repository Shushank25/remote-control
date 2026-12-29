# Design: forward secrecy and PAKE for pairing

Status: **design only, not implemented.** No code and no wire change yet.

This document comes from issue #32 and `docs/IDEAS.md` item B18. It is a
design note only. The pairing flow and the wire protocol stay as they are
until a later issue implements this.

## Summary

Today the pairing code is used directly to derive every session key. If the
code leaks later, every past session can be decrypted. This note proposes a
design that adds forward secrecy and a password-authenticated key exchange
(PAKE) while keeping backward compatibility with the current token.

## How pairing works today

1. The laptop generates a 128-bit pairing code and an 8-byte host id.
2. Both are shown to the user (PAIRING line, QR code).
3. Phone and laptop each derive
   `master = PBKDF2(code, "rc-proto-v1|" + host_id)`.
4. Per session:
   `key_c2h = HKDF(master, session, "rc-v1-dir-0")`,
   `key_h2c = HKDF(master, session, "rc-v1-dir-1")`.
5. The host id and code never change unless the user runs `pairing --rotate`.

Limits of this design:

- The master key is static for the life of the pairing.
- All session keys trace back to one master key.
- If the code leaks, all past and future sessions are compromised.
- Both sides trust that the other has the code; there is no proof of
  knowledge.
- Relay control messages are unauthenticated (JSON over UDP).

## Threat model

We protect against:

- A network attacker who captures encrypted traffic today and learns the code
  later.
- An attacker on the LAN who tries to guess the code. The code is 128 bits,
  so brute force is infeasible, but the protocol must not help.
- A relay operator who reads or injects control messages.
- Someone with physical access to the laptop who reads `pairing.json`.

We do not protect against:

- An attacker who controls the phone or the laptop. A compromised endpoint
  means a compromised session.
- An attacker who learns the code and uses it in real time. Forward secrecy
  protects past sessions only.

## Goals

1. Forward secrecy: a leaked code must not reveal past session keys.
2. Authenticated pairing: both sides prove they know the code without sending
   it.
3. Keep the 128-bit token as the shared secret.
4. Keep backward compatibility: old phones and old hosts can still connect
   during a transition.
5. No change to the video or input protocol.

## Non-goals

1. Implementing the chosen PAKE now.
2. Changing the current pairing flow or user experience.
3. Replacing the 128-bit token with a human password.
4. Protecting against a compromised endpoint.
5. Relay control message authentication. This is a related item but is
   tracked separately.

## PAKE options

### SPAKE2 (RFC 9383)

A symmetric PAKE. Both sides share the same password. Each side sends one
message. The protocol derives a shared secret that both sides can use.

- Standard: RFC 9383 (final, 2023).
- Security: well studied, with formal proofs.
- Complexity: moderate. Requires group arithmetic (elliptic curve or finite
  field).
- Implementations: a Python library exists; porting to Kotlin is feasible.
- Fits peer-to-peer: both sides have the same code.

### CPace (IETF draft)

A symmetric PAKE based on (elliptic curve) Diffie-Hellman. Simpler than
SPAKE2.

- Standard: IETF draft (not yet an RFC).
- Security: analyzed, but fewer independent reviews than SPAKE2.
- Complexity: low. Fewer messages and simpler math.
- Implementations: fewer existing libraries.
- Fits peer-to-peer: yes.

### OPAQUE (RFC 9496)

An asymmetric PAKE. The server stores a password file, not the password
itself. The client proves knowledge of the password.

- Standard: RFC 9496 (final, 2023).
- Security: strong, with formal proofs. Resists pre-computation attacks.
- Complexity: high. Requires an OPRF and more round trips.
- Implementations: fewer, and more complex to port.
- Fits peer-to-peer: poorly. OPAQUE assumes a server that stores a password
  file. Both sides here share the same code; there is no "server" that stores
  a file.

## Recommendation

Use **SPAKE2**.

Reasons:

1. It is an RFC with formal security proofs.
2. It is a symmetric PAKE, which fits the peer-to-peer model where both sides
   share the same code.
3. Python implementations exist and can be ported to Kotlin.
4. It provides the shared secret needed for forward secrecy when combined with
   ephemeral Diffie-Hellman.
5. OPAQUE is overkill and does not fit the peer-to-peer model. CPace is
   promising but is still a draft with fewer implementations.

## Forward secrecy design

### Key derivation change

Today:

```
master = PBKDF2(code, "rc-proto-v1|" + host_id)
key_c2h = HKDF(master, session, "rc-v1-dir-0")
key_h2c = HKDF(master, session, "rc-v1-dir-1")
```

Proposed:

```
spake_secret = SPAKE2(code)              # interactive, per session
dh_shared    = X25519(eph_priv, peer_eph_pub)  # ephemeral DH
combined     = spake_secret || dh_shared
master       = HKDF(combined, "rc-proto-v2|" + host_id)
key_c2h      = HKDF(master, session, "rc-v2-dir-0")
key_h2c      = HKDF(master, session, "rc-v2-dir-1")
```

The SPAKE2 exchange proves both sides know the code. The ephemeral DH
provides forward secrecy: even if the code leaks later, the DH private keys
are gone, so past session keys cannot be recomputed.

### Handshake change

Current handshake (1 round trip):

1. Phone derives keys from code, sends encrypted HELLO.
2. Host opens with derived keys, replies HELLO_ACK.

Proposed handshake (2 round trips):

1. Phone sends HELLO with SPAKE2 message A and an ephemeral public key.
   This packet is not encrypted, because no keys exist yet.
2. Host replies HELLO_ACK with SPAKE2 message B and its ephemeral public key.
3. Both sides run SPAKE2 and DH, then derive session keys.
4. Phone sends a key-confirmation packet encrypted with the new keys.
5. Host replies with key confirmation.

The key-confirmation step prevents an attacker from completing the handshake
without knowing the code.

### Backward compatibility

The current protocol version is 1. The proposed change uses version 2.

- A version 2 phone talking to a version 1 host: the host does not understand
  the new HELLO format. The phone falls back to version 1 (current behavior)
  after a timeout.
- A version 1 phone talking to a version 2 host: the host accepts version 1
  HELLOs and uses the current key derivation. Old phones keep working.
- The version field in the packet header (currently 1) selects the path.

Transition plan:

1. Ship version 2 hosts and phones that support both version 1 and version 2.
2. After one or two releases, drop version 1 support.

## Rotation and revocation

### Rotation

`pairing --rotate` generates a new code and host id. With the proposed
design:

- The new code is used for all new sessions.
- Old sessions already established are unaffected. Their keys came from the
  old code plus an ephemeral DH, and the DH keys are gone.
- The old code stops working for new sessions at once.
- The phone's saved pairing is updated on the next successful connection.

### Revocation

There is no central revocation list (peer-to-peer). Revocation works by
rotation:

- To revoke access, run `pairing --rotate`. The new code replaces the old one.
- Any phone with the old code cannot start a new session.
- Existing sessions are not terminated by rotation. They end naturally or on
  CLOSE.

### What leaks

If the code leaks:

- Future sessions: an attacker with the code can impersonate either side.
  Rotate the code.
- Past sessions: safe, thanks to ephemeral DH (forward secrecy).
- Relay control messages: still unauthenticated (separate issue).

## Protocol changes needed

1. Packet header version: bump from 1 to 2. Version 1 packets are still
   accepted for backward compatibility.
2. HELLO / HELLO_ACK: carry SPAKE2 messages and ephemeral public keys. New
   payload format.
3. Key confirmation: a new packet type or reuse of an existing one to confirm
   key derivation.
4. Key derivation: replace `PBKDF2(code, host_id)` with
   `SPAKE2(code) || X25519(...)`.
5. Wake helper: the wake path uses the same master key. It must also move to
   the new derivation or stay on version 1 for compatibility.
6. Beacon: no change. Host id and port are not secrets.
7. Relay: control messages should be authenticated (separate but related).

## Tests needed

1. SPAKE2 correctness: both sides derive the same shared secret from the same
   code.
2. SPAKE2 rejection: wrong code produces different secrets; handshake fails.
3. Forward secrecy: compromising the code does not reveal past session keys.
   Test with recorded ephemeral keys, then discard them.
4. Backward compatibility: version 1 phone connects to version 2 host and vice
   versa.
5. Key confirmation: handshake fails if key confirmation is missing or wrong.
6. Rotation: new code works; old code fails for new sessions.
7. Cross-language parity: Python and Kotlin derive the same keys. Extend
   `protocol_vectors.json`.
8. Relay authentication (separate): control messages are rejected without
   valid auth.

## Open questions

1. Which elliptic curve for SPAKE2 and X25519? Recommendation: X25519 for DH.
   The SPAKE2 group should be a well-known group; it can be the same or a
   separate one.
2. How many round trips can we afford? Current: 1. Proposed: 2. Is 2
   acceptable for the latency budget?
3. Should the wake helper also use PAKE, or keep the current derivation for
   simplicity?
4. Should relay control messages be authenticated as part of this work or a
   separate issue?

## References

- RFC 9383: SPAKE2, a Password-Authenticated Key Exchange.
- RFC 9496: OPAQUE.
- RFC 9180: Hybrid Public Key Encryption (HPKE), relevant for combining
  SPAKE2 and DH.
- RFC 7748: Elliptic Curves for Security (X25519).
- Current protocol: `docs/PROTOCOL.md`.
- Wake design: `docs/WAKE_PLAN.md`.
