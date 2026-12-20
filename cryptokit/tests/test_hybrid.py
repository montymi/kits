import unittest
from dataclasses import replace
from unittest.mock import patch

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from authkit.errors import NotPermitted
from authkit.proofs import verify_protected_proof
from cryptokit import (
    PROFILE, MAX_PAYLOAD, HybridProof, TrustedKeys, VerificationError,
    transcript, verify_hybrid,
)


class HybridTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ed = Ed25519PrivateKey.generate()
        cls.pq = MLDSA65PrivateKey.generate()
        cls.keys = TrustedKeys(cls.ed.public_key().public_bytes_raw(),
                               cls.pq.public_key().public_bytes_raw(), 7)
        cls.purpose = "hades.approval.v1"
        cls.payload = b'{"operation":"test","nonce":"fixture"}'
        message = transcript(cls.keys, cls.purpose, cls.payload)
        cls.proof = HybridProof(PROFILE, cls.keys.key_id, 7,
                                cls.ed.sign(message), cls.pq.sign(message))

    def verify(self, proof=None, keys=None, purpose=None, payload=None):
        verify_hybrid(
            self.keys if keys is None else keys,
            self.purpose if purpose is None else purpose,
            self.payload if payload is None else payload,
            self.proof if proof is None else proof,
        )

    def test_valid(self):
        self.verify()
        verify_protected_proof(self.keys, self.purpose, self.payload, self.proof)

    def test_each_signature_required(self):
        for field in ("ed25519", "mldsa65"):
            sig = getattr(self.proof, field)
            for bad in (b"", sig[:-1], bytes([sig[0] ^ 1]) + sig[1:]):
                with self.subTest(field=field, size=len(bad)):
                    with self.assertRaises(VerificationError):
                        self.verify(proof=replace(self.proof, **{field: bad}))

    def test_context_binding(self):
        for kwargs in (
            {"purpose": "hades.release.v1"},
            {"payload": self.payload + b" "},
            {"keys": replace(self.keys, epoch=8)},
            {"keys": replace(self.keys, ed25519=Ed25519PrivateKey.generate()
                            .public_key().public_bytes_raw())},
            {"keys": replace(self.keys, mldsa65=MLDSA65PrivateKey.generate()
                            .public_key().public_bytes_raw())},
        ):
            with self.subTest(fields=list(kwargs)):
                with self.assertRaises(VerificationError):
                    self.verify(**kwargs)

    def test_no_negotiation_or_downgrade(self):
        for changes in (
            {"profile": "ed25519"}, {"profile": ""},
            {"key_id": "wrong"}, {"epoch": 8}, {"epoch": True},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(VerificationError):
                    self.verify(proof=replace(self.proof, **changes))

    def test_malformed(self):
        for purpose in ("", "Hades", "x" * 65, "a\x00b", "aé"):
            with self.assertRaises(VerificationError):
                self.verify(purpose=purpose)
        for payload in (b"", b"x" * (MAX_PAYLOAD + 1), "not bytes"):
            with self.assertRaises(VerificationError):
                self.verify(payload=payload)
        for epoch in (0, -1, 2**64, True):
            with self.assertRaises(VerificationError):
                replace(self.keys, epoch=epoch)

    def test_backend_failure_and_adapter(self):
        with patch("cryptokit.MLDSA65PublicKey") as backend:
            backend.from_public_bytes.side_effect = UnsupportedAlgorithm("test")
            with self.assertRaises(VerificationError):
                self.verify()
            with self.assertRaises(NotPermitted):
                verify_protected_proof(self.keys, self.purpose, self.payload, self.proof)
        with self.assertRaises(NotPermitted):
            verify_protected_proof(self.keys, self.purpose, self.payload,
                                   replace(self.proof, mldsa65=b""))


if __name__ == "__main__":
    unittest.main()
