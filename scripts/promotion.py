"""Reusable CI builder: test one immutable image and emit claims, never Hades receipts.

The protected workflow runs this from a pinned Kits checkout, outside candidate code.
Only disposable test context enters test containers. Registry/OIDC credentials never do.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import secrets
import subprocess
import tempfile
from pathlib import Path

# Load the pinned, standard-library-only shared helper without importing app dependencies.
_helpers = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "authkit/src/authkit/digests.py")
)
canonical, digest, tree_digest = (
    _helpers[k] for k in ("canonical", "digest", "tree_digest")
)

CHECKS = ("authkit", "signed_out", "authenticated", "pkce", "logout", "revoked")
RELEASE_FIELDS = {"revision", "origin", "image", "config", "manifest", "authkit"}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def read_json(path: Path, *, limit=65536):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("missing or oversized evidence input")
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def relative(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and all(
            re.fullmatch(r"[A-Za-z0-9_@+-][A-Za-z0-9._@+-]*", p)
            and p not in (".", "..")
            for p in value.split("/")
        )
    )


def spec(path: Path):
    record = read_json(path)
    if (
        not isinstance(record, dict)
        or set(record)
        != {
            "origin",
            "dockerfile",
            "authkit_path",
            "config_path",
            "manifest_path",
            "commands",
        }
        or not re.fullmatch(r"https://[a-z0-9-]+\.montymi\.com", record["origin"])
        or not relative(record["dockerfile"])
        or set(record["commands"]) != set(CHECKS)
    ):
        raise ValueError("invalid promotion specification")
    for key in ("authkit_path", "config_path", "manifest_path"):
        value = record[key]
        if (
            not isinstance(value, str)
            or not value.startswith("/")
            or not relative(value[1:])
        ):
            raise ValueError("invalid image evidence path")
    for check in CHECKS:
        cmd = record["commands"][check]
        if (
            not isinstance(cmd, dict)
            or set(cmd) != {"argv", "timeout_s"}
            or not isinstance(cmd["argv"], list)
            or not 1 <= len(cmd["argv"]) <= 32
            or any(
                not isinstance(a, str) or not a or len(a) > 512 or "\0" in a
                for a in cmd["argv"]
            )
            or type(cmd["timeout_s"]) is not int
            or not 1 <= cmd["timeout_s"] <= 600
        ):
            raise ValueError("invalid check command")
    return record


def record(release, checks, revision):
    if (
        not isinstance(release, dict)
        or set(release) != RELEASE_FIELDS
        or release["revision"] != revision
        or not SHA.fullmatch(revision)
        or not re.fullmatch(r"https://[a-z0-9-]+\.montymi\.com", release["origin"])
        or not all(
            DIGEST.fullmatch(release[k])
            for k in ("image", "config", "manifest", "authkit")
        )
        or checks != {k: "success" for k in ("build", *CHECKS)}
    ):
        raise ValueError("incomplete or mismatched promotion evidence")
    return {"release": release, "checks": checks}


def run(argv, *, cwd=None, input_=None, timeout=600, capture=False):
    # Candidate output stays in a private temporary file, never a workflow log/artifact.
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(
            argv,
            cwd=cwd,
            input=input_,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
        if result.returncode or output.tell() > 1024 * 1024:
            raise ValueError("promotion operation failed or exceeded output limits")
        output.seek(0)
        return output.read() if capture else b""


def checked_receipt(data, check):
    receipt = json.loads(data, object_pairs_hook=unique)
    if receipt != {"check": check, "outcome": "success", "skipped": 0}:
        raise ValueError("check did not report complete success without skips")


def build(args):
    args.output.unlink(missing_ok=True)
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*", args.repo)
        or not SHA.fullmatch(args.revision)
        or not os.environ.get("PROMOTION_TEST_CONTEXT")
    ):
        raise ValueError("exact source and disposable test context are required")
    # This context is provisioned independently in the protected test environment.
    context = json.loads(os.environ["PROMOTION_TEST_CONTEXT"], object_pairs_hook=unique)
    if (
        not isinstance(context, dict)
        or context.get("kind") != "disposable"
        or not context.get("tenant_id")
        or not context.get("issuer")
    ):
        raise ValueError("expected a disposable identity test context")
    source = args.source.resolve()
    conf = spec(source / ".github/promotion.json")
    if (
        run(["git", "rev-parse", "HEAD"], cwd=source, capture=True).decode().strip()
        != args.revision
    ):
        raise ValueError("checkout does not match the workflow revision")
    run(["git", "diff", "--exit-code", "HEAD", "--"], cwd=source)
    image = "ghcr.io/" + args.repo
    tag = image + ":promotion-" + args.revision
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        metadata = root / "image.json"
        run(
            [
                "docker",
                "buildx",
                "build",
                "--platform",
                "linux/amd64",
                "--provenance=false",
                "--push",
                "--metadata-file",
                str(metadata),
                "--tag",
                tag,
                "--file",
                conf["dockerfile"],
                ".",
            ],
            cwd=source,
            timeout=1800,
        )
        image_digest = read_json(metadata)["containerimage.digest"]
        if not DIGEST.fullmatch(image_digest):
            raise ValueError("builder did not report an immutable image digest")
        immutable = image + "@" + image_digest
        # Create, never start, for independent filesystem observation of the image tested.
        box = (
            run(
                ["docker", "create", "--entrypoint", "/usr/bin/env", immutable],
                capture=True,
            )
            .decode()
            .strip()
        )
        if not re.fullmatch(r"[0-9a-f]{64}", box):
            raise ValueError("unconfirmed image container")
        try:
            for key, filename in (
                ("authkit_path", "authkit"),
                ("config_path", "config.json"),
                ("manifest_path", "entry.json"),
            ):
                run(["docker", "cp", box + ":" + conf[key], str(root / filename)])
            config = read_json(root / "config.json")
            manifest = read_json(root / "entry.json")
            if (
                not isinstance(config, dict)
                or not config
                or canonical(config) != (root / "config.json").read_bytes()
                or not isinstance(manifest, dict)
                or manifest.get("repo") != args.repo
                or manifest.get("url", "").rstrip("/") != conf["origin"]
                or canonical(manifest) != (root / "entry.json").read_bytes()
            ):
                raise ValueError("image metadata is not canonical for this candidate")
            release = {
                "revision": args.revision,
                "origin": conf["origin"],
                "image": image_digest,
                "authkit": tree_digest(root / "authkit"),
                "config": digest(canonical(config)),
                "manifest": digest(canonical(manifest)),
            }
        finally:
            run(["docker", "rm", "-v", box])
        checks = {"build": "success"}
        for check in CHECKS:
            command = conf["commands"][check]
            name = "promotion-" + secrets.token_hex(8) + "-" + check
            try:
                output = run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--name",
                        name,
                        "--cap-drop",
                        "ALL",
                        "--security-opt",
                        "no-new-privileges",
                        "--pids-limit",
                        "256",
                        "--memory",
                        "2g",
                        "-e",
                        "PROMOTION_TEST_CONTEXT",
                        "--entrypoint",
                        "/usr/bin/env",
                        immutable,
                        *command["argv"],
                    ],
                    timeout=command["timeout_s"],
                    capture=True,
                )
            finally:
                # A timed-out Docker client is not proof its container stopped.
                # --rm already removes completed checks; remove by our random name too.
                try:
                    run(["docker", "rm", "-f", "-v", name], timeout=30)
                except ValueError:
                    pass
            checked_receipt(output, check)
            checks[check] = "success"
            print(f"{check}: success (no skips)", flush=True)
        args.output.write_bytes(canonical(record(release, checks, args.revision)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    candidate = sub.add_parser("build")
    candidate.add_argument("--source", type=Path, required=True)
    candidate.add_argument("--repo", required=True)
    candidate.add_argument("--revision", required=True)
    candidate.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("record")
    verify.add_argument("path", type=Path)
    verify.add_argument("--revision", required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args)
        else:
            body = read_json(args.path)
            if set(body) != {"release", "checks"}:
                raise ValueError("invalid promotion record")
            record(body["release"], body["checks"], args.revision)
            if canonical(body) != args.path.read_bytes():
                raise ValueError("noncanonical promotion record")
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        parser.exit(1, "Promotion evidence refused; no operator receipt was written.\n")


if __name__ == "__main__":
    main()
