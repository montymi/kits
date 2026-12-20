#!/usr/bin/env python3
"""Bind CryptoKit/AuthKit conformance to candidate and published wheel bytes.

This helper does not resolve dependencies, download releases, or grant approval.
The release workflow verifies GitHub attestations separately. Only the two
candidate distributions are accepted, at this checkout's exact versions and
with this checkout's importable source bytes.
"""

from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tomllib
import zipfile

from check_wheel import source_files


KITS = ("authkit", "cryptokit")
ROOT = Path(__file__).resolve().parents[1]
DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class ArtifactError(ValueError):
    """An artifact cannot be tied to the reviewed source and conformance run."""


def versions(repo: Path) -> dict[str, str]:
    return {
        kit: tomllib.loads((repo / kit / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        for kit in KITS
    }


def wheel_name(kit: str, version: str) -> str:
    return f"montymi_{kit}-{version}-py3-none-any.whl"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wheels(directory: Path, repo: Path, *, complete: bool) -> dict[str, Path]:
    """Reject wrong versions, extra distributions, and changed package contents."""
    if not directory.is_dir():
        raise ArtifactError("candidate wheel directory is missing")
    expected = {wheel_name(kit, version): (kit, version) for kit, version in versions(repo).items()}
    found = {}
    for path in sorted(directory.glob("*.whl")):
        if path.name not in expected:
            raise ArtifactError(f"unexpected candidate wheel: {path.name}")
        kit, version = expected[path.name]
        metadata_prefix = f"montymi_{kit}-{version}.dist-info/"
        try:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                if len(names) != len(set(names)):
                    raise ArtifactError("candidate wheel has duplicate archive members")
                package = BytesParser().parsebytes(archive.read(metadata_prefix + "METADATA"))
                if package.get("Name") != f"montymi-{kit}" or package.get("Version") != version:
                    raise ArtifactError("candidate wheel metadata differs from this checkout")
                expected_source = source_files(repo / kit)
                actual_source = {name for name in names if not name.endswith("/") and not name.startswith(metadata_prefix)}
                if actual_source != expected_source:
                    raise ArtifactError(f"candidate wheel source file set differs: {kit}")
                for name in expected_source:
                    if archive.read(name) != (repo / kit / "src" / name).read_bytes():
                        raise ArtifactError(f"candidate wheel source bytes differ: {kit}/{name}")
        except (zipfile.BadZipFile, KeyError):
            raise ArtifactError(f"candidate wheel metadata is unreadable: {path.name}") from None
        found[kit] = path
    if complete and set(found) != set(KITS):
        raise ArtifactError("both candidate wheels are required")
    if not complete and not found:
        raise ArtifactError("supplied distribution has no candidate wheel")
    return found


def stage(directory: Path, output: Path, repo: Path) -> None:
    candidates = wheels(directory, repo, complete=False)
    output.mkdir(parents=True, exist_ok=True)
    for path in candidates.values():
        target = output / path.name
        if target.exists():
            raise ArtifactError("candidate staging must not replace existing files")
        shutil.copyfile(path, target)


def released_files(kit: str, version: str) -> set[str]:
    files = {wheel_name(kit, version), f"montymi_{kit}-{version}.tar.gz"}
    if kit == "authkit":
        files.add(f"montymi-authkit-{version}.tgz")
    return files


def verify_sums(directory: Path, expected: set[str]) -> None:
    records = {}
    for line in (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)", line)
        if not match or match[2] in records:
            raise ArtifactError("release checksum manifest is malformed or duplicated")
        records[match[2]] = match[1]
    if set(records) != expected:
        raise ArtifactError("release checksum manifest does not name the exact release files")
    actual = {path.name for path in directory.iterdir()}
    if actual != expected | {"SHA256SUMS"}:
        raise ArtifactError("downloaded release file set differs from the manifest")
    for name, expected_digest in records.items():
        if not (directory / name).is_file() or digest(directory / name) != expected_digest:
            raise ArtifactError(f"published checksum differs: {name}")


def published_pair(kit: str, directory: Path, evidence: Path, output: Path, repo: Path, source: str) -> None:
    """Recheck published bytes with the exact companion used before publication."""
    current = versions(repo)
    verify_sums(directory, released_files(kit, current[kit]))
    candidates = wheels(evidence, repo, complete=True)
    released = wheels(directory, repo, complete=False)
    if set(released) != {kit}:
        raise ArtifactError("published wheel does not name the requested kit")
    record = json.loads((evidence / "provenance.json").read_text(encoding="utf-8"))
    if (record.get("schema") != "montymi.cryptokit.conformance-provenance"
            or record.get("version") != 1
            or record.get("source", {}).get("checked_out_commit") != source
            or record.get("source", {}).get("worktree_clean") is not True):
        raise ArtifactError("prepublication conformance does not identify this clean checkout")
    bound = {}
    for item in record.get("candidate_wheels", []):
        name = item.get("distribution")
        if name not in {f"montymi-{candidate}" for candidate in KITS} or name in bound:
            raise ArtifactError("prepublication candidate set differs")
        bound[name] = item
    if len(bound) != len(KITS):
        raise ArtifactError("prepublication evidence needs both candidate wheels")
    for candidate, path in candidates.items():
        item = bound[f"montymi-{candidate}"]
        recorded_digest = item.get("sha256", "")
        if (item.get("file") != path.name or item.get("version") != current[candidate]
                or not isinstance(recorded_digest, str) or not DIGEST.fullmatch(recorded_digest)
                or item.get("installed_archive_sha256") != recorded_digest
                or digest(path) != recorded_digest):
            raise ArtifactError(f"prepublication wheel differs from its installed archive: {candidate}")
    if digest(released[kit]) != digest(candidates[kit]):
        raise ArtifactError("published wheel differs from the wheel tested before publication")
    output.mkdir(parents=True, exist_ok=False)
    for candidate, path in candidates.items():
        shutil.copyfile(released[kit] if candidate == kit else path, output / path.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("stage", "check"):
        sub = commands.add_parser(command)
        sub.add_argument("--dist", type=Path, required=True)
        if command == "stage":
            sub.add_argument("--output", type=Path, required=True)
    sub = commands.add_parser("published")
    sub.add_argument("--kit", choices=KITS, required=True)
    sub.add_argument("--dist", type=Path, required=True)
    sub.add_argument("--evidence", type=Path, required=True)
    sub.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "stage":
            stage(args.dist, args.output, ROOT)
        elif args.command == "check":
            wheels(args.dist, ROOT, complete=True)
        else:
            source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            published_pair(args.kit, args.dist, args.evidence, args.output, ROOT, source)
    except (ArtifactError, OSError, UnicodeError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
