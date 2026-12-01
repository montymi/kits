"""floor.json names only kits that exist here, each floor a version at or below the kit's own."""

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def version(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def main() -> int:
    floor = json.loads((ROOT / "floor.json").read_text())
    assert floor.get("montymi") == 1, "floor.json is format 1"
    bad = 0
    for kit, entry in floor["kits"].items():
        project = ROOT / kit / "pyproject.toml"
        if not project.is_file():
            print(f"{kit}: no such kit here")
            bad += 1
            continue
        current = tomllib.loads(project.read_text())["project"]["version"]
        if not entry.get("why"):
            print(f"{kit}: a floor needs its reason")
            bad += 1
        if version(entry["floor"]) > version(current):
            print(f"{kit}: floor {entry['floor']} is above the kit's own version {current}")
            bad += 1
        else:
            print(f"{kit}: floor {entry['floor']} (kit at {current})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
