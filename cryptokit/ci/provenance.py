"""Record the dependencies and candidate artifacts used by conformance CI.

This is inspectable build evidence, not an authenticated attestation or a claim
that another machine will produce byte-identical wheels. It makes no network
requests and records only selected metadata, never the environment or host paths.
"""

from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import importlib.metadata as metadata
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tomllib
import zipfile


CANDIDATES = {"montymi-authkit", "montymi-cryptokit"}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
# Matches one line of the project's own lock file.
# nosemgrep: opengrep-rules.python.lang.security.audit.regex_dos
PIN = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9_,.-]+\])?"
    r"==([A-Za-z0-9.!+_-]+)((?:\s+--hash=sha256:[0-9a-f]{64})+)\Z"
)


class EvidenceError(ValueError):
    """A required input is absent or disagrees with the recorded environment."""


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def read(path: Path, label: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise EvidenceError(f"cannot read {label}") from None


def file_record(path: Path, repo: Path, raw: bytes | None = None) -> dict:
    try:
        relative = path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        raise EvidenceError("lock and manifest inputs must belong to the checkout") from None
    data = read(path, relative) if raw is None else raw
    return {"path": relative, "sha256": hashlib.sha256(data).hexdigest()}


def python_locks(paths: list[Path], repo: Path) -> tuple[dict[str, str], list[dict]]:
    """Accept the committed, fully resolved pip locks, not their resolver inputs."""
    pins: dict[str, str] = {}
    files = []
    for path in paths:
        raw = read(path, "Python lock")
        files.append(file_record(path, repo, raw))
        pending = ""
        count = 0
        for line in raw.decode("utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            continued = line.endswith("\\")
            pending += " " + (line[:-1].strip() if continued else line)
            if continued:
                continue
            match = PIN.fullmatch(pending.strip())
            if match is None:
                raise EvidenceError("Python lock must contain exact pins with SHA256 hashes")
            name, version = canonical(match[1]), match[2]
            if name in CANDIDATES:
                raise EvidenceError("candidate packages must come from the built wheels")
            if name in pins and pins[name] != version:
                raise EvidenceError(f"conflicting Python lock versions for {name}")
            pins[name] = version
            pending = ""
            count += 1
        if pending or count == 0:
            raise EvidenceError("Python lock is empty or has an unfinished requirement")
    if not files:
        raise EvidenceError("at least one Python lock is required")
    return pins, files


def generation_manifest(lock: Path, lock_digest: str, repo: Path) -> dict:
    """Check that a lock still describes its recorded inputs and interpreter."""
    manifest = lock.with_suffix(".metadata.json")
    raw = read(manifest, "Python lock generation manifest")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeError):
        raise EvidenceError("Python lock generation manifest is unreadable") from None
    if not isinstance(data, dict) or data.get("schema") != "cryptokit.python-lock-generation/1":
        raise EvidenceError("unsupported Python lock generation manifest")
    commit = data.get("generated_from_commit", "")
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise EvidenceError("lock generation has no complete source commit")
    output = data.get("output")
    if not isinstance(output, dict) or output.get("filename") != lock.name or output.get("sha256") != lock_digest:
        raise EvidenceError("Python lock differs from its generation manifest")
    if data.get("python") != platform.python_version() or data.get("implementation") != platform.python_implementation():
        raise EvidenceError("Python interpreter differs from the lock generation manifest")
    inputs = data.get("inputs")
    if not isinstance(inputs, list):
        raise EvidenceError("Python lock generation inputs are missing")
    expected = {
        file_record(lock.with_suffix(".in"), repo)["path"],
        "authkit/pyproject.toml", "cryptokit/pyproject.toml",
        "cryptokit/ci/requirements-build.in", "cryptokit/ci/generate-python-locks.py",
    }
    seen = set()
    for item in inputs:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise EvidenceError("Python lock generation input is malformed")
        path = item["path"]
        if path not in expected or path in seen:
            raise EvidenceError("Python lock generation input set differs from the resolver inputs")
        actual = file_record(repo / path, repo)
        if item.get("sha256") != actual["sha256"]:
            raise EvidenceError(f"Python lock generation input differs from checkout: {path}")
        seen.add(path)
    if seen != expected:
        raise EvidenceError("Python lock generation input set differs from the resolver inputs")
    return {
        **file_record(manifest, repo, raw),
        "generated_from_commit": commit,
        "python": data["python"],
        "implementation": data["implementation"],
    }


def installed_packages(pins: dict[str, str]) -> dict[str, str]:
    installed = {}
    for distribution in metadata.distributions():
        name = canonical(distribution.metadata["Name"])
        if name in installed:
            raise EvidenceError(f"duplicate installed distribution: {name}")
        installed[name] = distribution.version
    if set(installed) != set(pins) | CANDIDATES:
        raise EvidenceError("installed distributions differ from the locks and two candidate wheels")
    for name, version in pins.items():
        if installed[name] != version:
            raise EvidenceError(f"installed version differs from the lock: {name}")
    return installed


def candidate_wheels(directory: Path, installed: dict[str, str]) -> list[dict]:
    """Bind local wheel bytes to pip's installed direct-archive metadata."""
    candidates = {}
    for path in sorted(directory.glob("*.whl")):
        raw = read(path, "candidate wheel")
        digest = hashlib.sha256(raw).hexdigest()
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as wheel:
                records = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
                if len(records) != 1:
                    raise EvidenceError("candidate wheel must contain one distribution metadata record")
                package = BytesParser().parsebytes(wheel.read(records[0]))
        except (zipfile.BadZipFile, KeyError):
            raise EvidenceError("candidate wheel metadata is unreadable") from None
        name = canonical(package.get("Name", ""))
        version = package.get("Version", "")
        if name not in CANDIDATES or name in candidates:
            raise EvidenceError("candidate wheel directory must contain exactly the two candidate packages")
        if not version or installed.get(name) != version:
            raise EvidenceError(f"candidate wheel and installed version disagree: {name}")
        # pip records the digest of a directly installed wheel. The URL can name a
        # private runner directory, so it is inspected neither here nor in output.
        try:
            direct = json.loads(metadata.distribution(name).read_text("direct_url.json") or "null")
            archive = direct["archive_info"]
            installed_hash = archive.get("hashes", {}).get("sha256")
            if installed_hash is None and archive.get("hash", "").startswith("sha256="):
                installed_hash = archive["hash"][len("sha256="):]
        except (TypeError, KeyError, json.JSONDecodeError):
            raise EvidenceError(f"candidate installation has no archive digest: {name}") from None
        if installed_hash != digest:
            raise EvidenceError(f"candidate wheel differs from the installed archive: {name}")
        candidates[name] = {
            "file": path.name,
            "distribution": name,
            "version": version,
            "size_bytes": len(raw),
            "sha256": digest,
            "installed_archive_sha256": installed_hash,
        }
    if set(candidates) != CANDIDATES:
        raise EvidenceError("both candidate wheels are required")
    return [candidates[name] for name in sorted(candidates)]


def command(args: list[str], cwd: Path) -> str:
    try:
        # An argument list with no shell; every caller passes a fixed git command.
        # nosemgrep: opengrep-rules.python.lang.security.audit.dangerous-subprocess-use-audit
        result = subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        raise EvidenceError(f"required metadata command failed: {args[0]}") from None
    return result.stdout.strip()


def source_record(repo: Path, environment: dict, head: str | None, base: str | None) -> tuple[dict, dict]:
    checkout = command(["git", "rev-parse", "HEAD"], repo)
    if not COMMIT.fullmatch(checkout):
        raise EvidenceError("checkout does not identify a complete commit")
    if command(["git", "status", "--porcelain"], repo):
        raise EvidenceError("source checkout has uncommitted changes")
    source = {"checked_out_commit": checkout, "worktree_clean": True}
    for label, value in (("ci_event_commit", environment.get("GITHUB_SHA")),
                         ("pull_request_head", head), ("pull_request_base", base)):
        if value:
            if not COMMIT.fullmatch(value):
                raise EvidenceError(f"invalid complete commit for {label}")
            source[label] = value
    ci = {}
    for label, key in (("event", "GITHUB_EVENT_NAME"), ("job", "GITHUB_JOB")):
        value = environment.get(key)
        if value:
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value):
                raise EvidenceError(f"invalid CI {label}")
            ci[label] = value
    for label, key in (("run_id", "GITHUB_RUN_ID"), ("run_attempt", "GITHUB_RUN_ATTEMPT")):
        value = environment.get(key)
        if value:
            if not re.fullmatch(r"[1-9][0-9]{0,19}", value):
                raise EvidenceError(f"invalid CI {label}")
            ci[label] = int(value)
    return source, ci


def rust_record(manifest: Path, lock: Path, repo: Path) -> dict:
    toolchain = manifest.parent / "rust-toolchain.toml"
    toolchain_data = tomllib.loads(read(toolchain, "Rust toolchain pin").decode("utf-8"))
    channel = toolchain_data.get("toolchain", {}).get("channel", "")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", channel):
        raise EvidenceError("Rust toolchain must pin an exact stable version")
    rustc = command(["rustc", "--version"], manifest.parent)
    cargo = command(["cargo", "--version"], manifest.parent)
    if not rustc.startswith(f"rustc {channel} "):
        raise EvidenceError("active Rust compiler differs from the toolchain pin")
    manifest_data = tomllib.loads(read(manifest, "Rust manifest").decode("utf-8"))
    lock_data = tomllib.loads(read(lock, "Cargo lock").decode("utf-8"))
    packages = []
    for package in lock_data.get("package", []):
        item = {"name": package["name"], "version": package["version"]}
        if "source" in package:
            if package["source"] != "registry+https://github.com/rust-lang/crates.io-index":
                raise EvidenceError("Cargo lock contains an unsupported dependency source")
            checksum = package.get("checksum", "")
            if not SHA256.fullmatch(checksum):
                raise EvidenceError("Cargo registry dependency has no complete checksum")
            item.update({"registry": "crates.io", "checksum": checksum})
        if "dependencies" in package:
            item["dependencies"] = package["dependencies"]
        packages.append(item)
    root = manifest_data["package"]
    if not any(item["name"] == root["name"] and item["version"] == root["version"] for item in packages):
        raise EvidenceError("Cargo lock does not contain the manifest's package")
    return {
        "status": "recorded",
        "rustc": rustc,
        "cargo": cargo,
        "toolchain": {**file_record(toolchain, repo), "channel": channel},
        "manifest": file_record(manifest, repo),
        "lock": {**file_record(lock, repo), "format_version": lock_data["version"]},
        "packages": sorted(packages, key=lambda item: (item["name"], item["version"])),
    }


def build_record(args: argparse.Namespace, repo: Path, environment: dict) -> dict:
    pins, locks = python_locks(args.python_lock, repo)
    for path, record in zip(args.python_lock, locks, strict=True):
        record["generation_manifest"] = generation_manifest(path, record["sha256"], repo)
    installed = installed_packages(pins)
    wheels = candidate_wheels(args.wheel_dir, installed)
    source, ci = source_record(repo, environment, args.pr_head_sha, args.pr_base_sha)
    import cryptography
    from cryptography.hazmat.backends.openssl.backend import backend

    if cryptography.__version__ != installed["cryptography"]:
        raise EvidenceError("loaded cryptography differs from the installed distribution")
    return {
        "schema": "montymi.cryptokit.conformance-provenance",
        "version": 1,
        "authenticated_attestation": False,
        "bit_identical_build": "not_established",
        "source": source,
        "ci": ci,
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            "packages": [{"name": name, "version": installed[name]} for name in sorted(installed)],
            "locks": locks,
            "crypto_backend": {
                "library": "cryptography",
                "library_version": cryptography.__version__,
                "backend_version": backend.openssl_version_text(),
            },
        },
        "candidate_wheels": wheels,
        "rust": rust_record(args.rust_manifest, args.rust_lock, repo) if args.rust_manifest else {"status": "not_run"},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel-dir", required=True, type=Path)
    parser.add_argument("--python-lock", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--rust-manifest", type=Path)
    parser.add_argument("--rust-lock", type=Path)
    parser.add_argument("--pr-head-sha")
    parser.add_argument("--pr-base-sha")
    args = parser.parse_args()
    if bool(args.rust_manifest) != bool(args.rust_lock):
        parser.error("--rust-manifest and --rust-lock must be supplied together")
    try:
        record = build_record(args, Path(__file__).resolve().parents[2], os.environ)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (EvidenceError, UnicodeError, tomllib.TOMLDecodeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
