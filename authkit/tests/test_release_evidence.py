import json
from pathlib import Path

import pytest

from authkit.release_evidence import package_digest, sha256


def test_matches_promotion_verifier_wire_digest(tmp_path: Path):
    (tmp_path / "a.py").write_bytes(b"a")
    (tmp_path / "b.py").write_bytes(b"b")
    expected = sha256(json.dumps([["a.py", sha256(b"a")], ["b.py", sha256(b"b")]],
                                 separators=(",", ":")).encode())
    assert package_digest(tmp_path) == expected
    (tmp_path / "b.py").write_bytes(b"changed")
    assert package_digest(tmp_path) != expected


def test_missing_empty_or_link_refused(tmp_path: Path):
    with pytest.raises(ValueError):
        package_digest(tmp_path / "missing")
    with pytest.raises(ValueError):
        package_digest(tmp_path)
    (tmp_path / "a.py").write_bytes(b"a")
    (tmp_path / "link").symlink_to(tmp_path / "a.py")
    with pytest.raises(ValueError):
        package_digest(tmp_path)
