#!/usr/bin/env python3
"""A hash lock with the kits that are about to be released swapped in.

The reference app's lock (template/app/backend/requirements.txt) pins the last RELEASE of each kit
by URL and hash. To test a release before anyone approves it, the wheel the release just built
replaces that kit's entry, with the hash of the file itself:

    python scripts/pin_candidate.py LOCK [--prefix /wheels] dist/*.whl > candidate.txt
    pip install --require-hashes -r candidate.txt

so the candidate is installed the way an app would install it. A wheel for a kit the lock does not
name (coachkit: the reference app does not use it yet) changes nothing and is reported on stderr.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path


def dist_name(wheel: Path) -> str:
    """`montymi_authkit-0.3.2-py3-none-any.whl` is the distribution `montymi-authkit`."""
    return wheel.name.split("-", 1)[0].lower().replace("_", "-")


def uri_of(wheel: Path, prefix: str | None) -> str:
    return (
        f"file://{prefix.rstrip('/')}/{wheel.name}"
        if prefix
        else wheel.resolve().as_uri()
    )


def swap(
    lock: str, wheels: list[Path], prefix: str | None = None
) -> tuple[str, list[str], list[str]]:
    """(the new lock, the kits swapped in, the wheels the lock has no entry for).

    With `prefix` the entry names the wheel there (`file:///wheels/<name>`), for a lock that is
    installed inside a container where the wheels were copied; without it, where they are here."""
    swapped, unused = [], []
    for wheel in wheels:
        name = dist_name(wheel)
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        entry = re.compile(
            rf"^({re.escape(name)}(?:\[[^\]]*\])?) @ \S+ \\\n((?:[ \t]+--hash=\S+\\?\n?)+)",
            re.MULTILINE,
        )
        if not entry.search(lock):
            unused.append(wheel.name)
            continue
        lock = entry.sub(
            lambda m, w=wheel, d=digest: (
                f"{m[1]} @ {uri_of(w, prefix)} \\\n    --hash=sha256:{d}\n"
            ),
            lock,
            count=1,
        )
        swapped.append(name)
    return lock, swapped, unused


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    args = argv[1:]
    prefix = None
    if args[:1] == ["--prefix"]:
        prefix, args = args[1], args[2:]
    lock, swapped, unused = swap(
        Path(argv[0]).read_text(), [Path(a) for a in args], prefix
    )
    sys.stdout.write(lock)
    for name in swapped:
        print(f"pin_candidate: {name} is the candidate", file=sys.stderr)
    for name in unused:
        print(
            f"pin_candidate: {name} is not in the lock; not tested by the template",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
