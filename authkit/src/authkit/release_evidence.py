"""Non-secret release evidence. This describes bytes; it does not certify trust.

Use the same digest algorithm as Charon's promotion verifier over a cold, immutable
package directory (installed or vendored). Do not run against a mutable live tree.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def package_digest(root: Path) -> str:
    """Hash the actual tree, including relative names. Refuse links and special files."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("missing AuthKit directory")
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("unexpected entry in AuthKit")
        if path.is_file():
            files.append([path.relative_to(root).as_posix(), sha256(path.read_bytes())])
    if not files:
        raise ValueError("empty AuthKit directory")
    return sha256(json.dumps(files, separators=(",", ":")).encode())
