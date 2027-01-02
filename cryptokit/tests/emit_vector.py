"""Emit disposable public fixtures from the Python backend for Rust interoperability tests."""

import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from cryptokit import PROFILE, HybridProof, TrustedKeys, transcript
from cryptokit.wire import encode_envelope

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
ed = Ed25519PrivateKey.generate()
pq = MLDSA65PrivateKey.generate()
keys = TrustedKeys(ed.public_key().public_bytes_raw(), pq.public_key().public_bytes_raw(), 7)
payload = b'{"operation":"test","nonce":"fixture"}'
purpose = "hades.approval.v1"
message = transcript(keys, purpose, payload)
proof = HybridProof(PROFILE, keys.key_id, keys.epoch, ed.sign(message), pq.sign(message))
for name, value in {
    "ed.pub": keys.ed25519,
    "pq.pub": keys.mldsa65,
    "ed.sig": proof.ed25519,
    "pq.sig": proof.mldsa65,
    "payload": payload,
    "transcript": message,
    "key-id": keys.key_id.encode("ascii"),
    "purpose": purpose.encode("ascii"),
    "epoch": str(keys.epoch).encode("ascii"),
    "envelope.json": encode_envelope(payload, proof),
}.items():
    (out / name).write_bytes(value)
