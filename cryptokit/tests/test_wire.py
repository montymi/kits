"""Functional transport conformance for the existing proof profile."""

import base64
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from authkit.errors import NotPermitted
from authkit.proofs import verify_protected_envelope
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from cryptokit import (
    MAX_PAYLOAD,
    PROFILE,
    HybridProof,
    TrustedKeys,
    VerificationError,
    transcript,
)
from cryptokit.wire import (
    MAX_ENVELOPE_BYTES,
    decode_envelope,
    encode_envelope,
    verify_envelope,
)


class WireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ed = Ed25519PrivateKey.generate()
        cls.pq = MLDSA65PrivateKey.generate()
        cls.keys = TrustedKeys(
            cls.ed.public_key().public_bytes_raw(),
            cls.pq.public_key().public_bytes_raw(),
            7,
        )
        cls.purpose = "symphony.admission.v1"
        # Transport preserves opaque bytes; interpreting JSON belongs to callers.
        cls.payload = b'\x00\xff{"operation":"fixture"}\n'
        cls.proof = cls.signed(cls.keys, cls.payload)
        cls.raw = encode_envelope(cls.payload, cls.proof)

    @classmethod
    def signed(cls, keys, payload):
        message = transcript(keys, cls.purpose, payload)
        return HybridProof(
            PROFILE, keys.key_id, keys.epoch, cls.ed.sign(message), cls.pq.sign(message)
        )

    def changed(self, **changes):
        document = json.loads(self.raw)
        document.update(changes)
        return json.dumps(document, separators=(",", ":")).encode()

    def test_roundtrip_preserves_payload_and_adapter_contract(self):
        payload, proof = decode_envelope(self.raw)
        self.assertEqual((payload, proof), (self.payload, self.proof))
        self.assertEqual(encode_envelope(payload, proof), self.raw)
        self.assertEqual(verify_envelope(self.keys, self.purpose, self.raw), self.payload)
        self.assertEqual(verify_protected_envelope(self.keys, self.purpose, self.raw), self.payload)
        document = json.loads(self.raw)
        self.assertEqual(list(document), ["alg", "epoch", "kid", "payload", "sig"])
        self.assertEqual(document["epoch"], "7")
        self.assertTrue(all(type(value) is str for value in document.values()))
        formatted = json.dumps(document, indent=2).encode()
        self.assertEqual(decode_envelope(formatted), (payload, proof))

    def test_epoch_boundaries_are_lossless_and_checked_against_trust(self):
        for epoch in (1, 2**53 + 1, 2**64 - 1):
            with self.subTest(epoch=epoch):
                keys = replace(self.keys, epoch=epoch)
                proof = self.signed(keys, self.payload)
                raw = encode_envelope(self.payload, proof)
                self.assertEqual(json.loads(raw)["epoch"], str(epoch))
                self.assertEqual(decode_envelope(raw)[1].epoch, epoch)
                self.assertEqual(verify_envelope(keys, self.purpose, raw), self.payload)
                with self.assertRaises(VerificationError):
                    verify_envelope(self.keys, self.purpose, raw)

    def test_exact_fields_and_string_types(self):
        document = json.loads(self.raw)
        for name in document:
            for value in (None, True, 7, 7.0, [], {}):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(VerificationError):
                        decode_envelope(self.changed(**{name: value}))
            missing = {key: value for key, value in document.items() if key != name}
            with self.assertRaises(VerificationError):
                decode_envelope(json.dumps(missing).encode())
        with self.assertRaises(VerificationError):
            decode_envelope(self.changed(public_key="untrusted"))
        duplicate = self.raw[:-1] + b',"epoch":"7"}'
        with self.assertRaises(VerificationError):
            decode_envelope(duplicate)
        escaped_duplicate = self.raw[:-1] + b',"\\u0065poch":"7"}'
        with self.assertRaises(VerificationError):
            decode_envelope(escaped_duplicate)

    def test_epoch_and_profile_encoding(self):
        for epoch in ("0", "01", "+1", "-1", "1.0", "1e0", " 1", "1 ", "", str(2**64)):
            with self.subTest(epoch=epoch):
                with self.assertRaises(VerificationError):
                    decode_envelope(self.changed(epoch=epoch))
        for alg in ("Ed25519", "", PROFILE + ".next"):
            with self.assertRaises(VerificationError):
                decode_envelope(self.changed(alg=alg))
        for kid in ("", "f" * 95, "F" * 96, "g" * 96):
            with self.assertRaises(VerificationError):
                decode_envelope(self.changed(kid=kid))

    def test_canonical_base64_and_fixed_signature_packing(self):
        document = json.loads(self.raw)
        for name in ("payload", "sig"):
            for value in ("", "A", document[name] + "=", "a+b/", "a b", "a\nb"):
                with self.subTest(name=name, value=value[:40]):
                    with self.assertRaises(VerificationError):
                        decode_envelope(self.changed(**{name: value}))
        # YR decodes to the same byte as YQ in permissive decoders, but is not the
        # canonical representation required by this transport contract.
        with self.assertRaises(VerificationError):
            decode_envelope(self.changed(payload="YR"))
        self.assertEqual(decode_envelope(self.changed(payload="YQ"))[0], b"a")
        for size in (3372, 3374):
            encoded = base64.urlsafe_b64encode(b"x" * size).rstrip(b"=").decode()
            with self.assertRaises(VerificationError):
                decode_envelope(self.changed(sig=encoded))

    def test_input_and_payload_bounds(self):
        for raw in (
            "not bytes",
            bytearray(self.raw),
            b"",
            b"\xff",
            b"\xef\xbb\xbf" + self.raw,
            b"[]",
            b"null",
            self.raw + b"false",
            b"[" * 1500 + b"]" * 1500,
            b" " * (MAX_ENVELOPE_BYTES + 1),
        ):
            with self.subTest(kind=type(raw).__name__):
                with self.assertRaises(VerificationError):
                    decode_envelope(raw)
        proof = replace(self.proof, epoch=2**64 - 1)
        maximum = encode_envelope(b"x" * MAX_PAYLOAD, proof)
        self.assertEqual(MAX_ENVELOPE_BYTES, 1_402_804)
        self.assertEqual(len(maximum), MAX_ENVELOPE_BYTES)
        self.assertEqual(len(decode_envelope(maximum)[0]), MAX_PAYLOAD)
        for payload in (b"", b"x" * (MAX_PAYLOAD + 1), "not bytes"):
            with self.assertRaises(VerificationError):
                encode_envelope(payload, self.proof)

    def test_encoder_rejects_structurally_invalid_evidence(self):
        for changes in (
            {"epoch": True},
            {"epoch": 0},
            {"epoch": 2**64},
            {"key_id": "bad"},
            {"profile": "Ed25519"},
            {"ed25519": b""},
            {"mldsa65": b""},
            {"ed25519": bytearray(self.proof.ed25519)},
        ):
            with self.subTest(changes=list(changes)):
                with self.assertRaises(VerificationError):
                    encode_envelope(self.payload, replace(self.proof, **changes))

    def test_adapter_maps_transport_verification_and_availability_failures(self):
        for raw in (b"{}", self.changed(epoch="8"), self.changed(payload="YQ")):
            with self.assertRaises(NotPermitted):
                verify_protected_envelope(self.keys, self.purpose, raw)
        with self.assertRaises(NotPermitted):
            verify_protected_envelope(self.keys, "hades.release.v1", self.raw)
        with patch("cryptokit.MLDSA65PublicKey") as backend:
            backend.from_public_bytes.side_effect = UnsupportedAlgorithm("test")
            with self.assertRaises(NotPermitted):
                verify_protected_envelope(self.keys, self.purpose, self.raw)
        with patch.dict("sys.modules", {"cryptokit.wire": None}):
            with self.assertRaises(NotPermitted):
                verify_protected_envelope(self.keys, self.purpose, self.raw)


if __name__ == "__main__":
    unittest.main()
