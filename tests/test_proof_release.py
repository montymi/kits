"""Release conformance must cover the installed and actually published bytes."""

import hashlib
import json
from pathlib import Path
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import proof_release


SOURCE = "a" * 40
VERSIONS = {"authkit": "0.5.0", "cryptokit": "0.1.0"}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for kit, version in VERSIONS.items():
        package = root / kit / "src" / kit
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(f'NAME = "{kit}"\n', encoding="utf-8")
        (root / kit / "pyproject.toml").write_text(
            f'[project]\nname = "montymi-{kit}"\nversion = "{version}"\n', encoding="utf-8"
        )
    return root


def wheel(directory, repo, kit, *, version=None, changed_source=False, extra_metadata=""):
    version = version or VERSIONS[kit]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / proof_release.wheel_name(kit, version)
    with zipfile.ZipFile(path, "w") as archive:
        prefix = f"montymi_{kit}-{version}.dist-info/"
        archive.writestr(prefix + "METADATA", f"Name: montymi-{kit}\nVersion: {version}\n{extra_metadata}")
        archive.writestr(
            f"{kit}/__init__.py",
            b"different source\n" if changed_source else (repo / kit / "src" / kit / "__init__.py").read_bytes(),
        )
    return path


def sums(directory):
    (directory / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
            for path in sorted(directory.iterdir()) if path.name != "SHA256SUMS"
        ), encoding="ascii",
    )


def release_fixture(tmp_path, repo, kit):
    evidence, released = tmp_path / "evidence", tmp_path / "published"
    released.mkdir()
    records = []
    for candidate, version in VERSIONS.items():
        path = wheel(evidence, repo, candidate)
        recorded = proof_release.digest(path)
        records.append({
            "distribution": f"montymi-{candidate}", "version": version,
            "file": path.name, "sha256": recorded, "installed_archive_sha256": recorded,
        })
        if candidate == kit:
            (released / path.name).write_bytes(path.read_bytes())
    record = {
        "schema": "montymi.cryptokit.conformance-provenance", "version": 1,
        "source": {"checked_out_commit": SOURCE, "worktree_clean": True},
        "candidate_wheels": records,
    }
    (evidence / "provenance.json").write_text(json.dumps(record), encoding="utf-8")
    for name in proof_release.released_files(kit, VERSIONS[kit]):
        if not name.endswith(".whl"):
            (released / name).write_bytes(b"release archive fixture")
    sums(released)
    return evidence, released


def test_supplied_candidate_is_copied_byte_for_byte_without_rebuilding(tmp_path, repo):
    candidate = wheel(tmp_path / "supplied", repo, "authkit")
    output = tmp_path / "staged"
    proof_release.stage(candidate.parent, output, repo)
    assert (output / candidate.name).read_bytes() == candidate.read_bytes()
    assert set(proof_release.wheels(output, repo, complete=False)) == {"authkit"}
    with pytest.raises(proof_release.ArtifactError, match="both candidate wheels"):
        proof_release.wheels(output, repo, complete=True)
    with pytest.raises(proof_release.ArtifactError, match="must not replace"):
        proof_release.stage(candidate.parent, output, repo)


@pytest.mark.parametrize("change", ["version", "source", "extra-module", "duplicate-member"])
def test_supplied_wheels_must_match_the_reviewed_source(tmp_path, repo, change):
    path = wheel(
        tmp_path / "supplied", repo, "authkit",
        version="0.4.1" if change == "version" else None,
        changed_source=change == "source",
    )
    if change in {"extra-module", "duplicate-member"}:
        with zipfile.ZipFile(path, "a") as archive:
            if change == "duplicate-member":
                with pytest.warns(UserWarning, match="Duplicate name"):
                    archive.writestr("authkit/__init__.py", "replacement")
            else:
                archive.writestr("authkit/unreviewed.py", "unexpected module")
    with pytest.raises(proof_release.ArtifactError):
        proof_release.stage(path.parent, tmp_path / "staged", repo)
    assert not (tmp_path / "staged").exists()


@pytest.mark.parametrize("kit", ["authkit", "cryptokit"])
def test_published_pair_uses_the_downloaded_wheel_and_original_companion(tmp_path, repo, kit):
    evidence, released = release_fixture(tmp_path, repo, kit)
    output = tmp_path / "pair"
    proof_release.published_pair(kit, released, evidence, output, repo, SOURCE)
    assert set(proof_release.wheels(output, repo, complete=True)) == set(VERSIONS)
    for candidate, version in VERSIONS.items():
        name = proof_release.wheel_name(candidate, version)
        expected = released / name if candidate == kit else evidence / name
        assert (output / name).read_bytes() == expected.read_bytes()


def test_republished_wheel_is_rejected_even_with_matching_release_checksum(tmp_path, repo):
    evidence, released = release_fixture(tmp_path, repo, "cryptokit")
    # Same package source and version, but different archive bytes: updating the
    # release's checksum must not attach prepublication test evidence to it.
    wheel(released, repo, "cryptokit", extra_metadata="X-Fixture-Rebuild: different\n")
    sums(released)
    with pytest.raises(proof_release.ArtifactError, match="wheel tested before publication"):
        proof_release.published_pair("cryptokit", released, evidence, tmp_path / "pair", repo, SOURCE)


@pytest.mark.parametrize("change", ["checksum", "missing-sdist", "wrong-source", "companion", "installed-hash"])
def test_release_evidence_cannot_be_substituted_or_incomplete(tmp_path, repo, change):
    evidence, released = release_fixture(tmp_path, repo, "authkit")
    provenance_path = evidence / "provenance.json"
    record = json.loads(provenance_path.read_text())
    if change == "checksum":
        (released / "montymi-authkit-0.5.0.tgz").write_bytes(b"changed archive")
    elif change == "missing-sdist":
        (released / "montymi_authkit-0.5.0.tar.gz").unlink()
        sums(released)
    elif change == "wrong-source":
        record["source"]["checked_out_commit"] = "b" * 40
    elif change == "companion":
        wheel(evidence, repo, "cryptokit", extra_metadata="X-Fixture-Rebuild: changed\n")
    elif change == "installed-hash":
        record["candidate_wheels"][0]["installed_archive_sha256"] = "0" * 64
    provenance_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(proof_release.ArtifactError):
        proof_release.published_pair("authkit", released, evidence, tmp_path / "pair", repo, SOURCE)
    assert not (tmp_path / "pair").exists()


@pytest.mark.parametrize("line", ["0" * 64 + "  ../outside\n", "not a checksum\n"])
def test_release_manifest_accepts_only_exact_asset_names(tmp_path, line):
    (tmp_path / "SHA256SUMS").write_text(line, encoding="ascii")
    with pytest.raises(proof_release.ArtifactError):
        proof_release.verify_sums(tmp_path, {"expected.whl"})
