#!/usr/bin/env bash
# Run the reference app's contract tests against the kits, installed one way or another. The
# tests do not know which: that is the point (template/README.md).
#
#   scripts/template.sh source                 the kits as they are in this checkout (every PR)
#   scripts/template.sh artifacts <dist>       the wheels and tarballs a release just built, installed
#                                              as an app would (before anyone approves it)
#   scripts/template.sh released <kit> <ver>   what was published: the release's own files, checked
#                                              against its SHA256SUMS and attestation (just after)
#
# The backend installs from the app's hash lock; the frontend is built and tested against the
# installed kits, and the contract tests drive both, served together, over HTTP.
# A kit that breaks an app breaks this first. Needs Python 3.11+, Node 20.19+ or 22.12+, and network.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mode="${1:?source, artifacts or released}"
shift
app="$root/template/app/backend"
fe="$root/template/app/frontend"
venv="${TEMPLATE_VENV:-$(mktemp -d)/venv}"
work="$(mktemp -d)"

python3 -m venv "$venv"
pip="$venv/bin/python -m pip install -q"
$pip --upgrade pip

# A browser kit's package directory: the kit itself (designkit) or its web/ half (coachkit).
web_dir() {
  if [ -f "$root/$1/package.json" ]; then echo "$root/$1"; elif [ -f "$root/$1/web/package.json" ]; then echo "$root/$1/web"; fi
}

# Install the reference app's hash lock with the candidate wheels in place of the released kits,
# after checking that what was built holds everything its source does.
install_candidate() {
  local dist="$1"
  shopt -s nullglob
  local wheels=("$dist"/*.whl) tarballs=("$dist"/*.tgz)
  for tgz in "${tarballs[@]}"; do
    kit="$(basename "$tgz" | sed -E 's/^montymi-([a-z]+)-.*/\1/')"
    dir="$(web_dir "$kit")"
    [ -n "$dir" ] && python3 "$root/scripts/check_tarball.py" "$dir" "$tgz"
  done
  if [ ${#wheels[@]} -eq 0 ]; then
    # A browser-only kit builds no wheel: the backend is checked against the kits as last released.
    echo "template: no Python wheel in $dist; the backend uses the last releases of the kits" >&2
    cp "$app/requirements.txt" "$work/candidate.txt"
  else
    for wheel in "${wheels[@]}"; do
      kit="$(basename "$wheel" | sed -E 's/^montymi_([a-z]+)-.*/\1/')"
      [ -d "$root/$kit/src" ] && python3 "$root/scripts/check_wheel.py" "$root/$kit" "$wheel"
    done
    python3 "$root/scripts/pin_candidate.py" "$app/requirements.txt" "${wheels[@]}" > "$work/candidate.txt"
  fi
  $pip --require-hashes -r "$work/candidate.txt"
  $pip --no-deps -e "$app"
}

# Build and test the frontend against the installed designkit. `npm ci` takes the lock (the last
# release's tarball, its integrity checked); a candidate then replaces it in node_modules only.
build_frontend() {
  local dist="${1:-}"
  (
    cd "$fe"
    npm ci --no-audit --no-fund --silent
    case "$mode" in
      source) npm install --no-save --install-links --no-audit --no-fund --silent \
                "$root/designkit" "$root/coachkit/web" ;;
      *) for tgz in "$dist"/montymi-designkit-*.tgz "$dist"/montymi-coachkit-*.tgz; do
           [ -f "$tgz" ] && npm install --no-save --no-audit --no-fund --silent "$tgz"
         done ;;
    esac
    npm run build --silent
    npm test --silent
  )
  export TEMPLATE_FRONTEND_DIST="$fe/dist"
}

case "$mode" in
  source)
    $pip -e "$root/authkit[fastapi]" -e "$root/langkit[fastapi]" -e "$root/coachkit" -e "$app"
    build_frontend
    ;;
  artifacts)
    dist="$(cd "${1:?the folder of built files}" && pwd)"
    shift
    install_candidate "$dist"
    build_frontend "$dist"
    ;;
  released)
    kit="${1:?a kit}"; ver="${2:?a version}"
    shift 2
    repo="${GITHUB_REPOSITORY:-montymi/kits}"
    base="https://github.com/${repo}/releases/download/${kit}-v${ver}"
    mkdir -p "$work/dist"
    files=()
    [ -f "$root/$kit/pyproject.toml" ] && files+=("montymi_${kit}-${ver}-py3-none-any.whl")
    [ -n "$(web_dir "$kit")" ] && files+=("montymi-${kit}-${ver}.tgz")
    [ ${#files[@]} -gt 0 ] || { echo "$kit has nothing to download" >&2; exit 1; }
    curl -fsSL -o "$work/SHA256SUMS" "$base/SHA256SUMS"
    for file in "${files[@]}"; do
      curl -fsSL -o "$work/dist/$file" "$base/$file"
      # The published bytes are the ones the release lists, and (when gh can) the ones it attested.
      (cd "$work/dist" && grep " $file\$" "$work/SHA256SUMS" | sha256sum -c -)
      if command -v gh >/dev/null && [ -n "${GH_TOKEN:-}" ]; then
        gh attestation verify "$work/dist/$file" --repo "$repo"
      fi
    done
    install_candidate "$work/dist"
    build_frontend "$work/dist"
    ;;
  *) echo "source, artifacts or released" >&2; exit 1 ;;
esac

$pip pytest httpx
cd "$root/template/contract"
exec "$venv/bin/python" -m pytest -q -p no:cacheprovider "$@"
