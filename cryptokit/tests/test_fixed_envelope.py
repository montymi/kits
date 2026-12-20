"""Verify a fixed Rust-produced proof through both installed Python interfaces."""

import base64
import hashlib
import json
from pathlib import Path
import unittest

from authkit.proofs import verify_protected_envelope
from cryptokit import TrustedKeys
from cryptokit.wire import decode_envelope, encode_envelope, verify_envelope


FIXTURE = Path(__file__).parent / "fixtures" / "hybrid-admission"
ADMISSION = Path(__file__).parents[1] / "examples" / "fixtures" / "symphony-admission.json"


class FixedEnvelopeTests(unittest.TestCase):
    def test_existing_rust_signatures_preserve_the_pinned_admission_payload(self):
        manifest = json.loads((FIXTURE / "manifest.json").read_text())
        for name, record in manifest["files"].items():
            data = (FIXTURE / name).read_bytes()
            self.assertEqual(len(data), record["size"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"])

        # Trust and expected operation are supplied independently of the envelope.
        keys = TrustedKeys(
            bytes.fromhex((FIXTURE / "ed25519.hex").read_text().strip()),
            bytes.fromhex((FIXTURE / "mldsa65.hex").read_text().strip()),
            7,
        )
        expected = json.loads(ADMISSION.read_text())["payload_base64url"]
        payload = base64.urlsafe_b64decode(expected + "=" * (-len(expected) % 4))
        raw = (FIXTURE / "envelope.json").read_bytes()
        self.assertEqual(verify_envelope(keys, "symphony.admission.v1", raw), payload)
        self.assertEqual(
            verify_protected_envelope(keys, "symphony.admission.v1", raw), payload
        )
        self.assertEqual(encode_envelope(*decode_envelope(raw)), raw)


if __name__ == "__main__":
    unittest.main()
