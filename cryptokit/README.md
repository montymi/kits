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

The CI job builds CryptoKit and AuthKit wheels, installs those candidate distributions,
and confirms that the imported modules do not come from editable source directories.
It exercises the verification and error contracts on Python 3.11 / cryptography 48.0.0
and Python 3.13 / cryptography 51.0.1. The latter job also passes public fixtures to
the Rust verifier. No production private material is involved.

The supported dependency floor is cryptography 48.0.0. Version 47 exposed the Python
API but its ordinary OpenSSL wheels could not perform ML-DSA operations. Version 48
added support with OpenSSL 3.5 or later; see the
[release notes](https://cryptography.io/en/48.0.0/changelog/). Custom source builds must
also supply a backend with ML-DSA support. The declared version range alone cannot
establish backend capability. A production integration must check that capability
before accepting protected work.

```sh
python -m pip wheel --no-deps --wheel-dir dist/cryptokit-demo ./cryptokit ./authkit
python -m pip install dist/cryptokit-demo/*.whl
python cryptokit/tests/check_installed.py
python -m unittest discover -s cryptokit/tests
export CRYPTOKIT_VECTOR_DIR="$(mktemp -d)"
python cryptokit/tests/emit_vector.py "$CRYPTOKIT_VECTOR_DIR"
cargo test --manifest-path cryptokit/rust/Cargo.toml
```

Run these commands from the repository root in a fresh virtual environment. The
standalone CI job validates the packaged CryptoKit consumer; the general template
and external JavaScript consumer gates still cover their existing integrations.

## Existing-operation conformance demonstration

`examples/admission_demo.py` uses the exact 963-byte `symphony.admission/1` payload
from the public `valid_entitled` test fixture shared by
[Symphony at e387ffc3](https://github.com/montymi/symphony/blob/e387ffc3a323ebc2c2d5f7cf34e260515dbf9090/docs/contracts/admission-vectors.json)
and [Charon at e1f5a6e3](https://github.com/montymi/charon/blob/e1f5a6e3d709966c5993e3c860609b65ca439219/auth-mcp/tests/vectors/admission.json).
Both files have Git blob `24280614f250a3901f2471911b12ce197c16a252`.
`examples/fixtures/symphony-admission.json` records the source commits, file digest,
payload digest and operation binding. Its synthetic commit and historical ticket
revision are fixture values, not current approved work.

The demonstration creates a disposable test key pair, verifies the unchanged payload
through CryptoKit and the installed AuthKit adapter, then reports the original actor,
service, ticket revision, text hash, repository, base commit and file-scope hash. It
interprets the same bytes supplied to verification. The optional export contains only
public keys, signatures, the payload, transcript, purpose and epoch for Rust verification:

```sh
export CRYPTOKIT_VECTOR_DIR="$(mktemp -d)"
python cryptokit/examples/admission_demo.py --vector-dir "$CRYPTOKIT_VECTOR_DIR"
cargo test --manifest-path cryptokit/rust/Cargo.toml
```

The output explicitly labels owner enrollment, business authorization, live claims and
execution as untested or not performed. It does not invoke either service, evaluate
their current policies, or consume an approval. The production Hades/Symphony envelope
remains its existing Ed25519 format; this example does not enable the prototype hybrid
profile there. Signing keys exist only in memory and are never exported. The operation
payload is fixed, but signatures are generated afresh: this does not replace external
primitive known-answer vectors or Rust-to-Python signing interoperability evidence.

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
