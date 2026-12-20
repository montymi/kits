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
It exercises the verification and error contracts in the two locked environments
below. Both environments verify the committed public reference vectors. The newer
environment also checks the prototype operation and existing admission payload in
both directions: Python signatures verified by Rust, and Rust signatures verified
by the installed Python CryptoKit and AuthKit APIs. No production private material
is involved.

| Environment | CPython | cryptography | Dependency lock |
| --- | --- | --- | --- |
| Minimum supported backend | 3.11.18 | 48.0.0 | `ci/requirements-py311.txt` |
| Newer backend | 3.13.18 | 51.0.1 | `ci/requirements-py313.txt` |

These locks target Ubuntu 24.04 / Linux x86_64 and include the build tools and
transitive AuthKit dependencies. Each job creates a fresh virtual environment and
requires exact versions and SHA256 hashes for every third-party package. Candidate
wheels are built with build isolation and dependency resolution disabled, then
installed locally without an index or dependency resolution. `pip check` and the
provenance recorder check the resulting environment. Package metadata retains its
supported version ranges; these CI locks do not narrow the consumer API contract.

Rust uses `rust/rust-toolchain.toml` (1.100.1) and the committed `rust/Cargo.lock`.
Run Cargo from `cryptokit/rust` so rustup selects the nested pin. Both interoperability
runs use `cargo test --locked`, which refuses changes to the reviewed dependency
resolution. The runner's native C/CMake tools and OS image are not pinned by these
files; this is dependency reproducibility, not a byte-identical native-build claim.

The supported dependency floor is cryptography 48.0.0. Version 47 exposed the Python
API but its ordinary OpenSSL wheels could not perform ML-DSA operations. Version 48
added support with OpenSSL 3.5 or later; see the
[release notes](https://cryptography.io/en/48.0.0/changelog/). Custom source builds must
also supply a backend with ML-DSA support. The declared version range alone cannot
establish backend capability. A production integration must check that capability
before accepting protected work.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip --isolated install --require-hashes --only-binary=:all: \
  -r cryptokit/ci/requirements-py313.txt
python -m pip --isolated wheel --no-index --no-deps --no-build-isolation \
  --wheel-dir dist/cryptokit-demo ./cryptokit ./authkit
python -m pip --isolated install --no-index --no-deps dist/cryptokit-demo/*.whl
python -m pip check
python cryptokit/tests/check_installed.py
python -m unittest discover -s cryptokit/tests
export CRYPTOKIT_VECTOR_DIR="$(mktemp -d)"
python cryptokit/tests/emit_vector.py "$CRYPTOKIT_VECTOR_DIR"
(cd cryptokit/rust && cargo test --locked)
```

Run these commands from the repository root with CPython 3.13.18 on the target
platform. The standalone CI job validates the packaged CryptoKit consumer; the
general template and external JavaScript consumer gates retain their own existing
integrations and are outside these lockfiles' scope.

### Fixed reference vectors and reverse interoperability

`tests/fixtures/standards` contains public reference cases from RFC 8032 and the
official NIST ACVP corpus. Its manifest records exact source revisions, case
identifiers and input hashes. Python and Rust verify the same committed public-key,
message and signature bytes. The ML-DSA case uses the profile's pure ML-DSA-65 and
empty-context variant. Normal tests use these local files and do not fetch upstream
data or regenerate expected signatures.

`rust/examples/emit_vector.rs` uses the locked AWS-LC backend to generate disposable
test keys and sign either the original test operation or an explicitly supplied
payload. Signing is confined to that example; the production API remains verify-only.
It requires a new output directory and exports only nine public fixture files.
`tests/check_rust_vector.py` compares those files with independently supplied purpose,
epoch and payload, checks byte-for-byte agreement of the key ID and transcript, then
verifies both signatures through the installed CryptoKit and AuthKit APIs.

```sh
# Keep the Python fixture directory from the preceding verification commands.
export RUST_VECTOR_DIR="$(mktemp -d)/public-vector"
(cd cryptokit/rust && cargo run --locked --example emit_vector -- "$RUST_VECTOR_DIR")
python cryptokit/tests/check_rust_vector.py "$RUST_VECTOR_DIR" \
  --expected-purpose hades.approval.v1 --expected-epoch 7 \
  --expected-payload "$CRYPTOKIT_VECTOR_DIR/payload"
```

The published primitive cases provide fixed, external expected results. The
cross-language operation fixtures exercise the prototype framing and both adapters
with fresh keys and signatures. These are distinct conformance checks; they do not
establish production trust in a key or standardize the private composite profile.

### Conformance evidence

After all checks pass, each job uploads `cryptokit-conformance-<variant>-<attempt>`
with both candidate wheels, the applicable lock files, and `provenance.json`. The
record includes the actual checkout commit, separate PR head/base and CI event
commits, run identity, exact Python and package versions, loaded crypto backend,
lock/generation-manifest hashes, and candidate-wheel digests. The Rust leg also
records the compiler, Cargo, toolchain pin and Cargo dependency/checksum inventory.
Both artifacts include the fixed reference corpus and its source manifest. The Rust
leg additionally includes both reverse-direction public fixtures and their JSON
verification reports, with each file's size and SHA256 digest.

The recorder verifies the lock-generation inputs against the current checkout,
the exact interpreter and installed distribution set, and each candidate wheel's
digest against pip's installed archive metadata. It refuses an incomplete or
inconsistent record. Local runner paths and environment contents are not emitted.
The checkout must be clean; keep generated outputs in ignored `dist/` or a temporary
directory. To produce the same record locally after both interoperability runs:

```sh
python cryptokit/ci/provenance.py \
  --wheel-dir dist/cryptokit-demo \
  --python-lock cryptokit/ci/requirements-py313.txt \
  --rust-manifest cryptokit/rust/Cargo.toml --rust-lock cryptokit/rust/Cargo.lock \
  --output dist/cryptokit-demo/provenance.json
```

This JSON is inspectable evidence from the conformance job. It is not an
authenticated attestation, independent approval, production receipt or proof of
byte-identical builds. The wheel artifacts remain unpublished test candidates.

### Updating the locks

Normal CI only installs committed locks. Generate updates separately with the
matching Python patch on Linux x86_64, using a clean checkout and a separate
maintenance environment containing `uv==0.13.15`:

```sh
python cryptokit/ci/generate-python-locks.py --python-version 3.13 \
  --upgrade --output-dir /tmp/cryptokit-lock-review
```

Repeat in CPython 3.11.18 for `--python-version 3.11`. Review and commit each `.txt`
with its `.metadata.json` companion. Commit changes to the resolver inputs/helper
before generation; the helper requires those bytes to match the named Git commit.
The generator records its pinned resolver,
target, actual checkout commit, input/helper hashes and output hash. A GitHub PR
checkout may be a merge commit; that generation commit is retained separately from
the later conformance source and PR head. Keep the test environment free of the
maintenance resolver so its installed packages still match the lock exactly.

For Rust, run `cargo generate-lockfile` from `cryptokit/rust`, review registry
sources/checksums and the resolved dependency closure, then run the existing tests
with `--locked`. Dependency changes require a reviewed PR and fresh conformance
evidence; they do not initiate package publication or runtime adoption.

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
(cd cryptokit/rust && cargo test --locked)
```

The output explicitly labels owner enrollment, business authorization, live claims and
execution as untested or not performed. It does not invoke either service, evaluate
their current policies, or consume an approval. The production Hades/Symphony envelope
remains its existing Ed25519 format; this example does not enable the prototype hybrid
profile there. Signing keys exist only in memory and are never exported. The operation
payload is fixed, but signatures are generated afresh. The separate reference-vector
tests and Rust-to-Python checks described above provide the other conformance inputs.

AuthKit's experimental `authkit.proofs.verify_protected_proof` adapter is explicitly
opt-in and denies if the verifier is unavailable; existing login, cookie, JWT and
signed sign-in code is untouched. CryptoKit is not added to release automation yet.

## Remaining before acceptance

- Close the deployed inventory/threat model gate (#17), review the provisional profile
  and dependency provenance. CI conformance dependencies are locked, and fixed
  external reference vectors and bidirectional checks are included; release dependency
  and provenance review remain required.
- Design strict wire decoding, trusted key registration/rotation/recovery and replay
  controls (#19); verify forged IdP claims cannot grant protected authority.
- Integrate protected catalog/admission/approval execution paths (#21); preserve
  legacy-only profiles on existing, explicitly non-protected paths during migration.
- Adopt the approved release in Charon, Connect, Sesh and CFManager, using existing
  AuthKit version and vendoring checks. No auto-release, key change or enforcement.
