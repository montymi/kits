#!/usr/bin/env bash
# Run the same packaged conformance before release, after release, and in PR CI.
# Usage: conformance.sh py311|py313 NEW_WORK_DIRECTORY [SUPPLIED_DIST]
# Supplied candidate wheel bytes are preserved; only missing candidates are built.
# Outputs: WORK/dist (both wheels; CryptoKit sdist if built), WORK/evidence (public
# fixtures, exact tested wheels, reviewed locks, and installed-input provenance).
# This tests CryptoKit's full Python suite and AuthKit's packaged proof/admission
# integration. AuthKit's complete suite and browser gate remain in generic kit CI.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
variant="${1:?py311 or py313}"
work="${2:?a new work directory}"
supplied="${3:-}"
[[ $# -ge 2 && $# -le 3 ]] || { echo "expected VARIANT WORK [SUPPLIED_DIST]" >&2; exit 2; }
case "$variant" in py311|py313) ;; *) echo "unknown conformance variant" >&2; exit 2 ;; esac
# Resolve caller-relative paths before switching to the checkout root. Never
# reuse a venv or evidence directory from an earlier invocation.
work="$(python -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$work")"
if [ -n "$supplied" ]; then
  supplied="$(cd "$supplied" && pwd)"
fi
[ ! -e "$work" ] || { echo "conformance needs a new work directory" >&2; exit 1; }
mkdir -p "$work/dist" "$work/evidence"
cd "$root"
python -m venv "$work/env"
python="$work/env/bin/python"
"$python" -m pip --isolated --disable-pip-version-check install \
  --index-url https://pypi.org/simple --require-hashes --only-binary=:all: \
  -r "cryptokit/ci/requirements-$variant.txt"

if [ -n "$supplied" ]; then
  "$python" scripts/proof_release.py stage --dist "$supplied" --output "$work/dist"
fi
shopt -s nullglob
for kit in authkit cryptokit; do
  candidates=("$work/dist/montymi_$kit-"*.whl)
  if [ ${#candidates[@]} -eq 0 ]; then
    "$python" -m pip --isolated --disable-pip-version-check wheel \
      --no-index --no-deps --no-build-isolation --wheel-dir "$work/dist" "./$kit"
    if [ "$kit" = cryptokit ]; then
      # setuptools is already hash-locked; do not introduce an unlocked build frontend.
      (cd cryptokit && "$python" -c \
        'import sys; from setuptools.build_meta import build_sdist; build_sdist(sys.argv[1])' "$work/dist")
    fi
  fi
done
"$python" scripts/proof_release.py check --dist "$work/dist"
"$python" -m pip --isolated --disable-pip-version-check install \
  --no-index --no-deps "$work/dist/"*.whl
"$python" -m pip check
"$python" cryptokit/tests/check_installed.py | tee "$work/evidence/installed-packages.json"
"$python" -m unittest discover -s cryptokit/tests
"$python" cryptokit/examples/admission_demo.py --vector-dir "$work/admission-vector" \
  | tee "$work/evidence/admission-conformance.json"

rust_args=()
if [ "$variant" = py313 ]; then
  "$python" cryptokit/tests/emit_vector.py "$work/cryptokit-vector"
  (
    # rustup reads the exact toolchain pin from this working directory.
    cd cryptokit/rust
    CRYPTOKIT_VECTOR_DIR="$work/cryptokit-vector" cargo test --locked
    CRYPTOKIT_VECTOR_DIR="$work/admission-vector" cargo test --locked
    cargo run --locked --example emit_vector -- "$work/cryptokit-rust-vector"
    cargo run --locked --example emit_vector -- "$work/admission-rust-vector" \
      "$work/admission-vector/payload" symphony.admission.v1
  )
  "$python" cryptokit/tests/check_rust_vector.py "$work/cryptokit-rust-vector" \
    --expected-purpose hades.approval.v1 --expected-epoch 7 \
    --expected-payload "$work/cryptokit-vector/payload" \
    --report "$work/evidence/rust-vector.json"
  "$python" cryptokit/tests/check_rust_vector.py "$work/admission-rust-vector" \
    --expected-purpose symphony.admission.v1 --expected-epoch 7 \
    --expected-payload "$work/admission-vector/payload" \
    --report "$work/evidence/rust-admission-vector.json"
  rust_args=(--rust-manifest cryptokit/rust/Cargo.toml --rust-lock cryptokit/rust/Cargo.lock)
fi
"$python" cryptokit/ci/provenance.py \
  --wheel-dir "$work/dist" --python-lock "cryptokit/ci/requirements-$variant.txt" \
  --output "$work/evidence/provenance.json" \
  --pr-head-sha "${PR_HEAD_SHA:-}" --pr-base-sha "${PR_BASE_SHA:-}" "${rust_args[@]}"
cp "$work/dist/"*.whl "$work/evidence/"
cp "cryptokit/ci/requirements-$variant.txt" \
  "cryptokit/ci/requirements-$variant.metadata.json" "$work/evidence/"
cp -R cryptokit/tests/fixtures/standards "$work/evidence/standard-vectors"
cp -R cryptokit/tests/fixtures/hybrid-admission "$work/evidence/hybrid-admission"
cp -R "$work/admission-vector" "$work/evidence/"
if [ "$variant" = py313 ]; then
  cp cryptokit/rust/Cargo.lock cryptokit/rust/rust-toolchain.toml "$work/evidence/"
  cp -R "$work/cryptokit-vector" "$work/cryptokit-rust-vector" \
    "$work/admission-rust-vector" "$work/evidence/"
fi
echo "CryptoKit Python suite and packaged AuthKit proof/admission conformance passed; evidence: $work/evidence"
