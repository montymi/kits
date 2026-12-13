#!/usr/bin/env python3
"""Every file a kit's source tree has is in the wheel built from it.

A kit installed from source (`pip install -e`) sees all its files, so a data file or a module the
build leaves out only breaks apps that install the release: it passes every test here and fails in
production. Compare the two:

    python scripts/check_wheel.py <kit dir> <wheel>

e.g. `langkit/` and `dist/montymi_langkit-0.4.0-py3-none-any.whl` (its `src/langkit/fixtures/
guide.json` is package data, which this is for). Exit 1, naming each missing file.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def source_files(kit_dir: Path) -> set[str]:
    """Paths of the files in the kit's importable packages, as they appear in a wheel."""
    found: set[str] = set()
    src = kit_dir / "src"
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if (
            not path.is_file()
            or SKIP_DIRS & set(rel.parts)
            or path.suffix in SKIP_SUFFIXES
        ):
            continue
        if rel.parts[0].endswith(".egg-info"):
            continue
        found.add(rel.as_posix())
    return found


def missing(kit_dir: Path, wheel: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as z:
        built = set(z.namelist())
    return sorted(source_files(kit_dir) - built)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    kit_dir, wheel = Path(argv[0]), Path(argv[1])
    lost = missing(kit_dir, wheel)
    for name in lost:
        print(f"check_wheel: {wheel.name} lacks {name}", file=sys.stderr)
    if not lost:
        print(f"check_wheel: {wheel.name} has every file of {kit_dir.name}/src")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
