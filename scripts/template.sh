#!/usr/bin/env bash
# Run the reference app's contract tests against the kits, installed one way or another. The
# tests do not know which: that is the point (template/README.md).
#
#   scripts/template.sh source              the kits as they are in this checkout (every PR)
#   scripts/template.sh artifacts <dist>    (next) the wheels a release just built, before approval
#
# A kit that breaks an app breaks this first. Needs Python 3.11+ and network for the other
# packages (fastapi, uvicorn, pytest ...).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mode="${1:?source or artifacts}"
shift
app="$root/template/app/backend"
venv="${TEMPLATE_VENV:-$(mktemp -d)/venv}"

python3 -m venv "$venv"
pip="$venv/bin/python -m pip install -q"
$pip --upgrade pip

case "$mode" in
  source)
    $pip -e "$root/authkit[fastapi]" -e "$root/langkit[fastapi]" -e "$app"
    ;;
  artifacts)
    # The release gate: the wheels a release just built, with the last released kits for the rest.
    echo "artifacts mode is the release-gate slice: not built yet" >&2
    exit 2
    ;;
  *) echo "source or artifacts" >&2; exit 1 ;;
esac

$pip pytest httpx
cd "$root/template/contract"
exec "$venv/bin/python" -m pytest -q -p no:cacheprovider "$@"
