"""Generate candidate conformance locks; normal CI only installs reviewed locks.

Run on the corresponding CPython minor version on Linux x86_64 with uv 0.13.15.
The output contains the complete build/runtime dependency set for the candidate
CryptoKit and AuthKit wheels. Package metadata keeps its supported version ranges.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

UV_VERSION = "0.13.15"
TARGET = "x86_64-manylinux_2_39"
ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
CI = ROOT / "ci"
PYTHONS = {"3.11": "py311", "3.13": "py313"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def committed_input_source(repo: Path, inputs: list[Path]) -> str:
    """Bind the resolver's exact input bytes to a committed source snapshot."""
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source):
        raise SystemExit("Cannot identify the lock-generation source commit")
    for path in inputs:
        relative = path.relative_to(repo).as_posix()
        try:
            committed = subprocess.check_output(
                ["git", "show", f"{source}:{relative}"], cwd=repo, stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            raise SystemExit(f"Lock-generation input is not committed at HEAD: {relative}") from None
        if path.read_bytes() != committed:
            raise SystemExit(f"Lock-generation input differs from HEAD: {relative}")
    return source


def generate(python_minor: str, output_dir: Path, upgrade: bool) -> None:
    actual_minor = f"{sys.version_info.major}.{sys.version_info.minor}"
    if platform.python_implementation() != "CPython" or actual_minor != python_minor:
        raise SystemExit(f"Run this command with CPython {python_minor}; found {platform.python_version()}")
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("Generate these runner-specific locks on Linux x86_64")
    suffix = PYTHONS[python_minor]
    inputs = [CI / f"requirements-{suffix}.in", REPO / "authkit" / "pyproject.toml", ROOT / "pyproject.toml"]
    tracked_inputs = [*inputs, CI / "requirements-build.in", Path(__file__).resolve()]
    # Only these inputs need a committed snapshot. Unrelated edits and generated
    # output files may remain in the checkout without changing their provenance.
    source = committed_input_source(REPO, tracked_inputs)
    version = subprocess.check_output(["uv", "--version"], text=True).split()
    if len(version) < 2 or version[:2] != ["uv", UV_VERSION]:
        raise SystemExit(f"Lock generation requires uv {UV_VERSION}")

    output_dir.mkdir(parents=True, exist_ok=True)
    lock = output_dir / f"requirements-{suffix}.txt"
    command = [
        "uv", "--no-config", "pip", "compile", *(str(path.relative_to(REPO)) for path in inputs),
        "--python", sys.executable,
        "--python-version", python_minor,
        "--python-platform", TARGET,
        "--no-python-downloads",
        "--default-index", "https://pypi.org/simple",
        "--keyring-provider", "disabled",
        "--no-sources",
        "--only-binary", ":all:",
        "--generate-hashes",
        "--custom-compile-command", f"python cryptokit/ci/generate-python-locks.py --python-version {python_minor}",
        "--output-file", str(lock),
    ]
    if upgrade:
        command.append("--upgrade")
    # Candidate locks use public PyPI. Do not inherit an additional package index
    # from a developer's environment. TLS/proxy and CA settings remain intact.
    environment = os.environ.copy()
    for name in (
        "UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS",
        "UV_CONSTRAINT", "UV_OVERRIDE", "UV_EXCLUDE", "UV_BUILD_CONSTRAINT",
        "UV_RESOLUTION", "UV_PRERELEASE", "UV_FORK_STRATEGY", "UV_EXCLUDE_NEWER",
    ):
        environment.pop(name, None)
    # An argument list with no shell; the arguments are fixed here or the maintainer's own.
    # nosemgrep: opengrep-rules.python.lang.security.audit.dangerous-subprocess-use-audit
    subprocess.run(command, cwd=REPO, env=environment, check=True)

    for line in lock.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and ";" in line:
            raise SystemExit("Runner-specific lock contains an unresolved environment marker")
    metadata = {
        "schema": "cryptokit.python-lock-generation/1",
        "generated_from_commit": source,
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "resolver": {"name": "uv", "version": UV_VERSION},
        "target": {"python_minor": python_minor, "platform": TARGET},
        "inputs": [{"path": str(path.relative_to(REPO)), "sha256": sha256(path)} for path in tracked_inputs],
        "output": {"filename": lock.name, "sha256": sha256(lock)},
    }
    if os.environ.get("GITHUB_RUN_ID"):
        metadata["github_actions"] = {
            "run_id": os.environ["GITHUB_RUN_ID"],
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        }
    manifest = output_dir / f"requirements-{suffix}.metadata.json"
    manifest.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {lock} and {manifest}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-version", choices=PYTHONS, required=True)
    parser.add_argument("--output-dir", type=Path, default=CI)
    parser.add_argument("--upgrade", action="store_true", help="Refresh existing candidate dependency pins")
    args = parser.parse_args()
    generate(args.python_version, args.output_dir.resolve(), args.upgrade)


if __name__ == "__main__":
    main()
