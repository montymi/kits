#!/usr/bin/env bash
# Run a real app's own checks against a candidate kit: next-template, the app that builds on
# @montymi/authkit, with the built tarball in place of the release it depends on.
#
#   scripts/consumer.sh <dist>      <dist> is the folder of built kit files (kit.sh build)
#
# The reference app (template.sh) exercises the kits we wrote it to exercise; this is the other
# direction: an app we did not write for the gate, on its own main, finding what the kits'
# own tests missed. A break here is a break in an app's build, typecheck or tests.
#
#   NEXT_TEMPLATE_DIR   a checkout to use instead of cloning (local runs)
#   NEXT_TEMPLATE_REF   branch or tag to clone (default main)
#
# Needs Node 24 (next-template pins it) and network. The browser tests (Playwright) are not run.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
dist="$(cd "${1:?the folder of built files}" && pwd)"

shopt -s nullglob
tarballs=("$dist"/montymi-authkit-*.tgz)
if [ ${#tarballs[@]} -eq 0 ]; then
  echo "consumer: no authkit tarball in $dist; next-template only uses authkit, nothing to try" >&2
  exit 0
fi
tgz="${tarballs[0]}"
python3 "$root/scripts/check_tarball.py" "$root/authkit/web" "$tgz"

src="${NEXT_TEMPLATE_DIR:-}"
if [ -z "$src" ]; then
  src="$(mktemp -d)/next-template"
  git clone -q --depth 1 --branch "${NEXT_TEMPLATE_REF:-main}" https://github.com/montymi/next-template.git "$src"
fi
# Work on a copy: the candidate goes into node_modules only, and never into the app's package.json.
work="$(mktemp -d)/app"
cp -r "$src" "$work"
rm -rf "$work/node_modules" "$work/.next"
cd "$work"
echo "consumer: next-template $(git -C "$src" rev-parse --short HEAD 2>/dev/null || echo '?') on node $(node --version)" >&2

npm ci --no-audit --no-fund --silent
npm install --no-save --no-audit --no-fund --silent "$tgz"
# The candidate really is what is installed: its version and compiled output are the built ones.
want="$(tar -xzOf "$tgz" package/package.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
have="$(node -p 'require("./node_modules/@montymi/authkit/package.json").version')"
[ "$want" = "$have" ] || { echo "consumer: installed authkit $have, not the candidate $want" >&2; exit 1; }
cmp -s <(tar -xzOf "$tgz" package/dist/signin.js) node_modules/@montymi/authkit/dist/signin.js \
  || { echo "consumer: node_modules does not hold the candidate's signin.js" >&2; exit 1; }

npm run typecheck --silent
npm run test:network --silent
npm run build --silent
echo "consumer: next-template typechecks, passes its network tests and builds on authkit $want" >&2
