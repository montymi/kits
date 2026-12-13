#!/usr/bin/env bash
# Run the reference app's contract tests against the kits, installed one way or another. The
# tests do not know which: that is the point (template/README.md).
#
#   scripts/template.sh source                 the kits as they are in this checkout (every PR)
#   scripts/template.sh artifacts <dist>       the wheels a release just built, installed from the
#                                              hash lock as an app would (before anyone approves it)
#   scripts/template.sh released <kit> <ver>   what was published: the release's own wheel, checked
#                                              against its SHA256SUMS and attestation (just after)
#
# A kit that breaks an app breaks this first. Needs Python 3.11+ and network for the other packages.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mode="${1:?source, artifacts or released}"
shift
app="$root/template/app/backend"
venv="${TEMPLATE_VENV:-$(mktemp -d)/venv}"
work="$(mktemp -d)"

python3 -m venv "$venv"
pip="$venv/bin/python -m pip install -q"
$pip --upgrade pip

# Install the reference app's hash lock with the candidate wheels in place of the released kits.
install_candidate() {
  local dist="$1"
  shopt -s nullglob
  local wheels=("$dist"/*.whl)
  if [ ${#wheels[@]} -eq 0 ]; then
    # A browser-only kit builds no wheel: the app is checked against the kits as last released.
    echo "template: no Python wheel in $dist; testing the last releases of the kits" >&2
    cp "$app/requirements.txt" "$work/candidate.txt"
  else
    for wheel in "${wheels[@]}"; do
      # Everything the source has must be in the wheel: a source install cannot see what it lacks.
      kit="$(basename "$wheel" | sed -E 's/^montymi_([a-z]+)-.*/\1/')"
      [ -d "$root/$kit/src" ] && python3 "$root/scripts/check_wheel.py" "$root/$kit" "$wheel"
    done
    python3 "$root/scripts/pin_candidate.py" "$app/requirements.txt" "${wheels[@]}" > "$work/candidate.txt"
  fi
  $pip --require-hashes -r "$work/candidate.txt"
  $pip --no-deps -e "$app"
}

case "$mode" in
  source)
    $pip -e "$root/authkit[fastapi]" -e "$root/langkit[fastapi]" -e "$app"
    ;;
  artifacts)
    install_candidate "$(cd "${1:?the folder of built wheels}" && pwd)"
    shift
    ;;
  released)
    kit="${1:?a kit}"; ver="${2:?a version}"
    shift 2
    base="https://github.com/${GITHUB_REPOSITORY:-montymi/kits}/releases/download/${kit}-v${ver}"
    wheel="montymi_${kit}-${ver}-py3-none-any.whl"
    mkdir -p "$work/dist"
    curl -fsSL -o "$work/dist/$wheel" "$base/$wheel"
    curl -fsSL -o "$work/SHA256SUMS" "$base/SHA256SUMS"
    # The published bytes are the ones the release lists, and (when gh can) the ones it attested.
    (cd "$work/dist" && grep " $wheel\$" "$work/SHA256SUMS" | sha256sum -c -)
    if command -v gh >/dev/null && [ -n "${GH_TOKEN:-}" ]; then
      gh attestation verify "$work/dist/$wheel" --repo "${GITHUB_REPOSITORY:-montymi/kits}"
    fi
    install_candidate "$work/dist"
    ;;
  *) echo "source, artifacts or released" >&2; exit 1 ;;
esac

$pip pytest httpx
cd "$root/template/contract"
exec "$venv/bin/python" -m pytest -q -p no:cacheprovider "$@"
