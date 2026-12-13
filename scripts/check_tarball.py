#!/usr/bin/env python3
"""An npm kit's tarball holds everything its source does, and everything it says it exports.

A browser kit installed from a checkout sees every file; one installed from its release sees only
the tarball. Two ways a tarball is wrong that nothing else notices: a file `npm pack` left out
(`files` does not list it), and an `exports` entry that points at a file that is not there, which
breaks the importing app's build and not the kit's own tests.

    python scripts/check_tarball.py <package dir> <tarball>

e.g. `designkit` and `dist/montymi-designkit-0.1.0.tgz`; `coachkit/web` for coachkit's screens.
Exit 1, naming each problem.
"""

from __future__ import annotations

import json
import sys
import tarfile
from pathlib import Path

SKIP_DIRS = {"node_modules", "__pycache__"}


def _targets(exports: object) -> list[str]:
    """Every file path an `exports` map points at (strings, at any depth)."""
    if isinstance(exports, str):
        return [exports]
    if isinstance(exports, dict):
        return [t for v in exports.values() for t in _targets(v)]
    return []


def problems(package_dir: Path, tarball: Path) -> list[str]:
    with tarfile.open(tarball) as tar:
        names = {
            m.name.removeprefix("package/") for m in tar.getmembers() if m.isfile()
        }
        manifest = json.loads(tar.extractfile("package/package.json").read())  # type: ignore[union-attr]
    found: list[str] = []
    src = package_dir / "src"
    for path in sorted(src.rglob("*")) if src.is_dir() else []:
        rel = path.relative_to(package_dir).as_posix()
        shipped = path.is_file() and not SKIP_DIRS & set(
            path.relative_to(package_dir).parts
        )
        if shipped and rel not in names:
            found.append(f"the tarball lacks {rel}")
    for target in _targets(manifest.get("exports")):
        if target.lstrip("./") not in names:
            found.append(f"exports names {target}, which is not in the tarball")
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    package_dir, tarball = Path(argv[0]), Path(argv[1])
    found = problems(package_dir, tarball)
    for line in found:
        print(f"check_tarball: {tarball.name}: {line}", file=sys.stderr)
    if not found:
        print(
            f"check_tarball: {tarball.name} has every file of {package_dir.name}/src and every export"
        )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
