# CryptoKit (experimental, #18)

This is an additive verification foundation, not a release or a replacement for Zitadel.
It uses standard library implementations of Ed25519 and pure ML-DSA-65 (FIPS 204,
empty ML-DSA context), using Python cryptography and Rust AWS-LC. The library selection
and the exact build still require security review; this is not a claim of FIPS validation,
independent audit, or production readiness.

## Provisional protocol

Only profile `montymi-ed25519-mldsa65-prototype-v1` is supported. No fallback or
algorithm negotiation. Trust the pair of public keys and epoch from an independently
authenticated registry, not the incoming proof or identity-provider token. The key ID
is lowercase hex SHA-384 of the ASCII bytes `montymi.cryptokit.keypair.v1` followed by
a zero byte, 32 raw Ed25519 public-key bytes, and 1952 raw ML-DSA-65 public-key bytes.
An epoch is an integer in [1, 2^64-1]. A purpose is an explicit operation/schema name
matching ASCII [a-z][a-z0-9.-]{0,63}.

The canonical transcript uses [DSSE PAE](https://github.com/dsse-lf/dsse/blob/master/protocol.md),
with type `montymi.cryptokit/<profile>/<purpose>`. The body is the raw 48-byte key
fingerprint, 8-byte big-endian epoch, and exact serialized payload bytes (1..1048576).
Both algorithms sign the identical transcript. Do not parse, reserialize or normalize
a signed body between verification and use. Proof metadata must match the trusted
pair and epoch. Require one raw 64-byte Ed25519 signature and one raw 3309-byte
ML-DSA-65 signature. Any invalid component or unavailable backend denies verification.

This is a private experimental profile using DSSE framing, not a standardized
JOSE/COSE composite algorithm or a new cryptographic primitive. No wire parser or
production signing API is supplied. Review the profile before assigning a stable
identifier. Caller-specific canonical serialization and authorization are separate:
bind principal/issuer, operation, resource, audience, nonce, expiry and policy version
in the payload; verify the expected values, consume nonces atomically, and check
enrollment, revocation and recovery independently. A verified signature is not a grant.
No protected operation should depend on an IdP-issued role alone (#19).

## Verification

The CI job installs the Python prototype and existing AuthKit separately; tests both
signatures, tampering, downgrade, epoch/key changes, context confusion and backend
failure. It generates disposable signing keys and exports only public keys, signatures,
payload and canonical transcript to exercise the Rust verifier against the same vector.
No production private material is involved.

```sh
python -m pip install -e cryptokit -e authkit
python -m unittest discover -s cryptokit/tests
export CRYPTOKIT_VECTOR_DIR="$(mktemp -d)"
python cryptokit/tests/emit_vector.py "$CRYPTOKIT_VECTOR_DIR"
cargo test --manifest-path cryptokit/rust/Cargo.toml
```

AuthKit's experimental `authkit.proofs.verify_protected_proof` adapter is explicitly
opt-in and denies if the verifier is unavailable; existing login, cookie, JWT and
signed sign-in code is untouched. CryptoKit is not added to release automation yet.

## Remaining before acceptance

- Close the deployed inventory/threat model gate (#17), review the provisional profile
  and dependency provenance, and add fixed external known-answer and bidirectional
  cross-language vectors. Lock and audit release dependencies.
- Design strict wire decoding, trusted key registration/rotation/recovery and replay
  controls (#19); verify forged IdP claims cannot grant protected authority.
- Integrate protected catalog/admission/approval execution paths (#21); preserve
  legacy-only profiles on existing, explicitly non-protected paths during migration.
- Adopt the approved release in Charon, Connect, Sesh and CFManager, using existing
  AuthKit version and vendoring checks. No auto-release, key change or enforcement.
