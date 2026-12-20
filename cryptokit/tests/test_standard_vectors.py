"""Verify published positive primitive cases using the installed Python backend."""

import hashlib
import json
from pathlib import Path
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "standards"


class StandardVectorTests(unittest.TestCase):
    def fixture(self, name):
        manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "montymi.cryptokit.public-standard-vectors/1")
        fixture = next(item for item in manifest["fixtures"] if item["id"] == name)
        self.assertEqual(fixture["expected"], "valid")
        values = {}
        for field in ("public_key", "message", "signature"):
            metadata = fixture["files"][field]
            value = bytes.fromhex((FIXTURES / metadata["path"]).read_text(encoding="ascii"))
            self.assertEqual(len(value), metadata["bytes"], field)
            self.assertEqual(hashlib.sha256(value).hexdigest(), metadata["sha256"], field)
            values[field] = value
        return fixture, values

    def test_rfc8032_ed25519_test2(self):
        fixture, values = self.fixture("rfc8032-ed25519-test2")
        self.assertEqual(fixture["algorithm"], "Ed25519")
        Ed25519PublicKey.from_public_bytes(values["public_key"]).verify(
            values["signature"], values["message"]
        )

    def test_nist_mldsa65_siggen_tg3_tc45(self):
        fixture, values = self.fixture("nist-mldsa65-tg3-tc45")
        self.assertEqual(fixture["algorithm"], "ML-DSA-65")
        source = fixture["source"]
        self.assertEqual(source["signatureInterface"], "external")
        self.assertEqual(source["preHash"], "pure")
        self.assertIs(source["externalMu"], False)
        self.assertEqual(source["context_hex"], "")
        MLDSA65PublicKey.from_public_bytes(values["public_key"]).verify(
            values["signature"], values["message"]
        )


if __name__ == "__main__":
    unittest.main()
