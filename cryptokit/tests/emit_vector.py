"""Emit disposable public fixtures from the Python backend for Rust interoperability tests."""

from pathlib import Path
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from cryptokit import TrustedKeys, transcript

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
ed = Ed25519PrivateKey.generate()
pq = MLDSA65PrivateKey.generate()
keys = TrustedKeys(ed.public_key().public_bytes_raw(), pq.public_key().public_bytes_raw(), 7)
payload = b'{"operation":"test","nonce":"fixture"}'
purpose = "hades.approval.v1"
message = transcript(keys, purpose, payload)
for name, value in {
    "ed.pub": keys.ed25519, "pq.pub": keys.mldsa65,
    "ed.sig": ed.sign(message), "pq.sig": pq.sign(message),
    "payload": payload, "transcript": message, "key-id": keys.key_id.encode("ascii"),
    "purpose": purpose.encode("ascii"), "epoch": str(keys.epoch).encode("ascii"),
}.items():
    (out / name).write_bytes(value)
