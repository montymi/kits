#!/usr/bin/env bash
# Exercise the installed AuthKit SQLite session implementation before and after release.
# Usage: sqlite_sessions.sh DIST_DIRECTORY NEW_WORK_DIRECTORY
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
[[ $# -eq 2 ]] || { echo "expected DIST_DIRECTORY NEW_WORK_DIRECTORY" >&2; exit 2; }
dist="$(cd "$1" && pwd)"
work="$(python -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$2")"
[ ! -e "$work" ] || { echo "session conformance needs a new work directory" >&2; exit 1; }
shopt -s nullglob
wheels=("$dist/"montymi_authkit-*.whl)
[ ${#wheels[@]} -eq 1 ] || { echo "expected one AuthKit wheel" >&2; exit 1; }
mkdir -p "$work/evidence"
python -m venv "$work/env"
python="$work/env/bin/python"
"$python" -m pip --isolated --disable-pip-version-check install \
  --index-url https://pypi.org/simple --only-binary=:all: \
  "${wheels[0]}[fastapi]" pytest
"$python" -m pip check
"$python" -I - "${wheels[0]}" "$work/evidence/installed.json" <<'PYVERIFY'
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import sys
import zipfile
from email.parser import BytesParser

import authkit.sqlite_sessions as sessions

wheel = Path(sys.argv[1]).resolve()
digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
distribution = metadata.distribution("montymi-authkit")
module = Path(sessions.__file__).resolve()
expected_module = Path(distribution.locate_file("authkit/sqlite_sessions.py")).resolve()
if module != expected_module:
    raise RuntimeError("SQLite sessions did not import from the installed distribution")
direct = json.loads(distribution.read_text("direct_url.json") or "null")
if direct["archive_info"]["hashes"]["sha256"] != digest:
    raise RuntimeError("Installed AuthKit archive differs from the supplied wheel")
with zipfile.ZipFile(wheel) as archive:
    records = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
    if len(records) != 1:
        raise RuntimeError("Expected one distribution metadata record")
    package = BytesParser().parsebytes(archive.read(records[0]))
    if package["Name"] != "montymi-authkit" or package["Version"] != distribution.version:
        raise RuntimeError("Installed AuthKit identity differs from the supplied wheel")
    if module.read_bytes() != archive.read("authkit/sqlite_sessions.py"):
        raise RuntimeError("Imported session implementation differs from the wheel")
report = {
    "schema": "authkit.sqlite-session-conformance/1",
    "python": platform.python_version(),
    "wheel": wheel.name,
    "wheel_sha256": digest,
    "module_sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
    "installed_import_verified": True,
    "packages": {
        name: metadata.version(name)
        for name in ("montymi-authkit", "cryptography", "fastapi", "httpx", "PyJWT", "pytest")
    },
}
Path(sys.argv[2]).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps(report, sort_keys=True))
PYVERIFY
"$python" -I -m pytest --import-mode=importlib -q \
  "$root/authkit/tests/test_sqlite_sessions.py" | tee "$work/evidence/tests.txt"
echo "Installed AuthKit SQLite session compatibility passed."
