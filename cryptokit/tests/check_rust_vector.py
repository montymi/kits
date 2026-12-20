"""Verify public Rust fixtures through installed CryptoKit and AuthKit wheels.

The fixture keys are a disposable test association, never an enrolled identity.
The expected operation purpose and payload are supplied separately by the test
caller. Successful conformance grants no runtime authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import authkit
from authkit.proofs import verify_protected_envelope, verify_protected_proof

import cryptokit
from cryptokit import PROFILE, HybridProof, TrustedKeys, transcript, verify_hybrid
from cryptokit.wire import encode_envelope, verify_envelope

PUBLIC_FILES = frozenset(
    {
        "ed.pub",
        "pq.pub",
        "ed.sig",
        "pq.sig",
        "payload",
        "transcript",
        "key-id",
        "purpose",
        "epoch",
        "envelope.json",
    }
)


def check_vector(
    vector_dir: Path,
    expected_purpose: str,
    expected_payload: bytes,
    expected_epoch: int,
) -> dict:
    """Check one complete public fixture against independently supplied inputs."""
    repo = Path(__file__).resolve().parents[2]
    for module in (authkit, cryptokit):
        if Path(module.__file__).resolve().is_relative_to(repo / module.__name__ / "src"):
            raise RuntimeError(f"{module.__name__} must be installed from its candidate wheel")

    entries = list(vector_dir.iterdir())
    if {entry.name for entry in entries} != PUBLIC_FILES or any(
        not entry.is_file() or entry.is_symlink() for entry in entries
    ):
        raise ValueError("fixture must contain exactly the ten public regular files")
    data = {name: (vector_dir / name).read_bytes() for name in PUBLIC_FILES}
    purpose = data["purpose"].decode("ascii")
    if purpose != expected_purpose or data["payload"] != expected_payload:
        raise ValueError("fixture does not match the caller's expected operation")
    epoch_text = data["epoch"].decode("ascii")
    epoch = int(epoch_text)
    if epoch_text != str(epoch) or epoch != expected_epoch:
        raise ValueError("fixture epoch does not match the caller's canonical expected epoch")
    keys = TrustedKeys(data["ed.pub"], data["pq.pub"], epoch)
    if data["key-id"] != keys.key_id.encode("ascii"):
        raise ValueError("Rust and Python key identifiers differ")
    if data["transcript"] != transcript(keys, expected_purpose, expected_payload):
        raise ValueError("Rust and Python transcript bytes differ")
    proof = HybridProof(PROFILE, keys.key_id, epoch, data["ed.sig"], data["pq.sig"])
    verify_hybrid(keys, expected_purpose, expected_payload, proof)
    verify_protected_proof(keys, expected_purpose, expected_payload, proof)
    if data["envelope.json"] != encode_envelope(expected_payload, proof):
        raise ValueError("Rust and Python envelope bytes differ")
    if verify_envelope(keys, expected_purpose, data["envelope.json"]) != expected_payload:
        raise ValueError("CryptoKit wire payload differs from the expected operation")
    if verify_protected_envelope(keys, expected_purpose, data["envelope.json"]) != expected_payload:
        raise ValueError("AuthKit wire payload differs from the expected operation")
    return {
        "type": "cryptokit.rust-python-conformance/1",
        "mode": "isolated_fixture",
        "producer": "aws-lc-rs",
        "profile": PROFILE,
        "purpose": expected_purpose,
        "epoch": epoch,
        "checks": {
            "expected_operation": "matched",
            "key_id": "matched",
            "transcript": "matched",
            "cryptokit_verification": "passed",
            "authkit_adapter": "passed",
            "wire_encoding": "matched",
            "cryptokit_wire_verification": "passed",
            "authkit_wire_adapter": "passed",
        },
        "files": {
            name: {"sha256": hashlib.sha256(value).hexdigest(), "size": len(value)}
            for name, value in sorted(data.items())
        },
        "authority": "disposable_test_pair_only",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vector_dir", type=Path)
    parser.add_argument("--expected-purpose", required=True)
    parser.add_argument("--expected-payload", type=Path, required=True)
    parser.add_argument("--expected-epoch", type=int, required=True)
    parser.add_argument("--report", type=Path, help="Write a new JSON report outside the fixture")
    args = parser.parse_args()
    if args.report is not None and args.report.resolve().is_relative_to(args.vector_dir.resolve()):
        parser.error("--report must be outside the ten-file public fixture directory")
    report = check_vector(
        args.vector_dir,
        args.expected_purpose,
        args.expected_payload.read_bytes(),
        args.expected_epoch,
    )
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as output:
            output.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
