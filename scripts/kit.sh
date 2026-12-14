#!/usr/bin/env bash
# One place that knows what a kit is. A kit is a folder with a Python package (pyproject.toml),
# a browser package (package.json, in the folder or in web/), or both. CI and the release
# workflow call this, and so can you:
#   scripts/kit.sh check <kit> <version>   every package in the kit says that version
#   scripts/kit.sh test  <kit>             lint and test every package in it
#   scripts/kit.sh build <kit> <outdir>    a wheel and sdist, and an npm tarball, into outdir
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cmd="${1:?check, test or build}"; kit="${2:?a kit}"
dir="$root/$kit"
[ -d "$dir" ] || { echo "no kit named $kit" >&2; exit 1; }

py=""; web=""
[ -f "$dir/pyproject.toml" ] && py="$dir"
if [ -f "$dir/package.json" ]; then web="$dir"; elif [ -f "$dir/web/package.json" ]; then web="$dir/web"; fi
[ -n "$py$web" ] || { echo "$kit has no pyproject.toml or package.json" >&2; exit 1; }

py_version() { python3 -c "import tomllib,sys; print(tomllib.load(open(sys.argv[1],'rb'))['project']['version'])" "$1/pyproject.toml"; }
web_version() { node -p "require('$1/package.json').version"; }

case "$cmd" in
  check)
    want="${3:?a version}"
    if [ -n "$py" ]; then got="$(py_version "$py")"; [ "$got" = "$want" ] || { echo "::error::$kit/pyproject.toml says $got, not $want" >&2; exit 1; }; fi
    if [ -n "$web" ]; then got="$(web_version "$web")"; [ "$got" = "$want" ] || { echo "::error::${web#"$root"/}/package.json says $got, not $want" >&2; exit 1; }; fi
    ;;
  test)
    if [ -n "$py" ]; then
      # A kit is tested with its siblings' source beside it, not a published copy.
      [ "$kit" = authkit ] || python -m pip install -q -e "$root/authkit[fastapi]"
      (cd "$py" && python -m pip install -q -e '.[test]' && ruff check src tests && python -m pytest -q)
    fi
    if [ -n "$web" ]; then
      [ "$web" = "$root/designkit" ] || (cd "$root/designkit" && npm ci --silent)
      (cd "$web" && npm ci --silent && npm test && npm run typecheck)
    fi
    ;;
  build)
    out="$(mkdir -p "${3:?an output folder}" && cd "$3" && pwd)"
    [ -z "$py" ] || (cd "$py" && python -m pip install -q build && python -m build --outdir "$out")
    # npm pack runs the package's prepack (a TypeScript kit builds its JavaScript there), so its
    # dependencies must be installed first.
    [ -z "$web" ] || (cd "$web" && npm ci --silent --no-audit --no-fund && npm pack --silent --pack-destination "$out")
    ;;
  *) echo "check, test or build" >&2; exit 1 ;;
esac
