"""Canonical bytes and bounded package-tree digests shared with the operator tooling."""

import hashlib
import json
from pathlib import Path


def canonical(value: object) -> bytes:
    """The exact JSON bytes shared by reports, CI records and operator comparison."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def tree_digest(root: Path) -> str:
    """Hash the actual installed/vendored tree, including bytecode and package data.

    No generated file is silently excluded. Use the same immutable image for CI and
    deployment, and inspect it before executing candidate code. A runtime file change
    changes the report; the complete OCI digest remains a separate required observation.
    """
    if root.is_symlink() or not root.is_dir():
        raise ValueError("missing package directory")
    files, total = [], 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("unexpected package entry")
        if path.is_file():
            size = path.stat().st_size
            total += size
            if len(files) >= 1024 or total > 16 * 1024 * 1024:
                raise ValueError("package tree exceeds report limits")
            data = path.read_bytes()
            if len(data) != size:
                raise ValueError("package changed during observation")
            files.append([path.relative_to(root).as_posix(), digest(data)])
    if not files:
        raise ValueError("empty package directory")
    # Preserve verify_promotion.py's existing list encoding for compatibility.
    return digest(json.dumps(files, separators=(",", ":")).encode())
