#!/usr/bin/env bash
# Test the actual release archive, never the source checkout's import path.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
dist="$(cd "${1:?wheel directory}" && pwd)"
out="$(mkdir -p "${2:?evidence directory}" && cd "$2" && pwd)"
shopt -s nullglob
wheels=("$dist"/montymi_observationkit-*.whl)
[ "${#wheels[@]}" -eq 1 ] || { echo "Expected exactly one ObservationKit wheel" >&2; exit 1; }
wheel="${wheels[0]}"
python3 "$root/scripts/check_wheel.py" "$root/observationkit" "$wheel"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python3 -m venv "$work/venv"
"$work/venv/bin/python" -m pip install -q "$wheel[test]"
cd "$work"
PYTHONPATH= "$work/venv/bin/python" "$root/observationkit/ci/verify_install.py" "$wheel" "$out/install.json"
PYTHONPATH= "$work/venv/bin/python" -m pytest -q --junitxml="$out/tests.xml" "$root/observationkit/tests"
