"""Verify an existing admission fixture through installed CryptoKit and AuthKit.

This is an isolated conformance example. It neither enrolls a key nor authorizes,
claims, or executes work. Disposable signing keys exist only in this process.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from authkit.proofs import verify_protected_envelope, verify_protected_proof
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from cryptokit import PROFILE, HybridProof, TrustedKeys, transcript, verify_hybrid
from cryptokit.wire import encode_envelope, verify_envelope

FIXTURE = Path(__file__).parent / "fixtures" / "symphony-admission.json"
PURPOSE = "symphony.admission.v1"


def load_fixture() -> tuple[dict, bytes]:
    """Read pinned public test data; preserve its serialized payload byte for byte."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    encoded = fixture["payload_base64url"]
    payload = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    if hashlib.sha256(payload).hexdigest() != fixture["payload_sha256"]:
        raise RuntimeError("the pinned admission fixture payload changed")
    return fixture, payload


def correlation_fields(statement: dict) -> dict:
    """Select evidence fields from verified fixture bytes, without granting authority."""
    return {
        "issuer": statement["issuer"],
        "audience": statement["audience"],
        "initiating_subject": statement["initiating_subject"],
        "service_id": statement["service"]["id"],
        "service_subject": statement["service"]["styx_subject"],
        "statement_id": statement["statement_id"],
        "ticket_id": statement["ticket"]["id"],
        "ready_revision": statement["ticket"]["ready_revision"],
        "text_hash": statement["ticket"]["text_hash"],
        "repo": statement["repo"],
        "base_commit": statement["base_commit"],
        "file_scope_hash": statement["file_scope_hash"],
    }


def demonstrate(vector_dir: Path | None = None) -> dict:
    fixture, payload = load_fixture()
    ed = Ed25519PrivateKey.generate()
    pq = MLDSA65PrivateKey.generate()
    # This test-only association is supplied directly. It is not an enrolled owner root.
    keys = TrustedKeys(ed.public_key().public_bytes_raw(), pq.public_key().public_bytes_raw(), 7)
    message = transcript(keys, PURPOSE, payload)
    proof = HybridProof(PROFILE, keys.key_id, keys.epoch, ed.sign(message), pq.sign(message))
    envelope = encode_envelope(payload, proof)

    verify_hybrid(keys, PURPOSE, payload, proof)
    verify_protected_proof(keys, PURPOSE, payload, proof)
    verified_payload = verify_envelope(keys, PURPOSE, envelope)
    adapter_payload = verify_protected_envelope(keys, PURPOSE, envelope)
    if verified_payload != payload or adapter_payload != payload:
        raise RuntimeError("serialized verification changed the pinned payload bytes")

    # Interpret bytes returned by the verifier before correlating admission data.
    # Caller acceptance policy remains separate; this fixture confers no authority.
    statement = json.loads(verified_payload)
    binding = correlation_fields(statement)
    if statement["type"] != "symphony.admission/1" or binding != fixture["binding"]:
        raise RuntimeError("the pinned fixture no longer has its recorded operation binding")

    public_inputs = {
        "ed.pub": keys.ed25519,
        "pq.pub": keys.mldsa65,
        "ed.sig": proof.ed25519,
        "pq.sig": proof.mldsa65,
        "payload": payload,
        "transcript": message,
        "key-id": keys.key_id.encode("ascii"),
        "purpose": PURPOSE.encode("ascii"),
        "epoch": str(keys.epoch).encode("ascii"),
        "envelope.json": envelope,
    }
    if vector_dir is not None:
        vector_dir.mkdir(parents=True, exist_ok=True)
        for name, value in public_inputs.items():
            (vector_dir / name).write_bytes(value)

    return {
        "type": "cryptokit.admission-conformance/1",
        "mode": "isolated_fixture",
        "operation_contract": statement["type"],
        "fixture_source": fixture["source"],
        "profile": PROFILE,
        "purpose": PURPOSE,
        "payload_sha256": fixture["payload_sha256"],
        "binding": binding,
        "checks": {
            "pinned_payload_bytes": "matched",
            "cryptokit_verification": "passed",
            "authkit_adapter": "passed",
            "cryptokit_wire_verification": "passed",
            "authkit_wire_adapter": "passed",
            "fixture_binding": "matched",
        },
        "files": {
            name: {"sha256": hashlib.sha256(value).hexdigest(), "size": len(value)}
            for name, value in sorted(public_inputs.items())
        },
        "authority": {
            "key_association": "disposable_test_pair",
            "owner_enrollment": "not_tested",
            "business_authorization": "not_evaluated",
            "runtime_claim": "not_performed",
            "execution": "not_performed",
        },
        "private_keys_exported": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--vector-dir", type=Path, help="Export public Rust interoperability inputs"
    )
    args = parser.parse_args()
    print(json.dumps(demonstrate(args.vector_dir), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
