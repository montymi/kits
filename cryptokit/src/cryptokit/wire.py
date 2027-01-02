"""Transport adapter for the existing, experimental hybrid proof profile.

The five string fields extend Charon/Symphony's ``alg/kid/payload/sig`` envelope
convention with a lossless decimal epoch. ``sig`` packs the two fixed-size raw
signatures in profile order: Ed25519, then ML-DSA-65. The payload and the existing
signed transcript are unchanged.

Decoding produces untrusted evidence. Trusted keys and the expected purpose are
always supplied separately. After verification the caller must apply its existing
operation/schema, authority, lifetime and replay checks to the exact returned
bytes. A consumer's tighter limits, such as admission's 32 KiB payload limit,
remain its responsibility. This module neither enrolls keys nor grants authority.
"""

from __future__ import annotations

import base64
import binascii
import json
import re

from cryptokit import (
    MAX_PAYLOAD,
    PROFILE,
    HybridProof,
    TrustedKeys,
    VerificationError,
    verify_hybrid,
)

_ED_SIGNATURE_BYTES = 64
_PQ_SIGNATURE_BYTES = 3309
_SIGNATURE_BYTES = _ED_SIGNATURE_BYTES + _PQ_SIGNATURE_BYTES
_MAX_EPOCH = 2**64 - 1
_FIELDS = frozenset({"alg", "epoch", "kid", "payload", "sig"})
_EPOCH = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
_KEY_ID = re.compile(r"[0-9a-f]{96}", re.ASCII)
_BASE64URL = re.compile(r"[A-Za-z0-9_-]+", re.ASCII)


def _encoded_length(size: int) -> int:
    return (size * 4 + 2) // 3


_MAX_HEADER_BYTES = len(
    json.dumps(
        {"alg": PROFILE, "epoch": str(_MAX_EPOCH), "kid": "f" * 96, "payload": "", "sig": ""},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
)
# The largest compact valid envelope is exactly 1,402,804 bytes. Additional JSON
# formatting is accepted only when it fits within the same bounded input budget.
MAX_ENVELOPE_BYTES = (
    _MAX_HEADER_BYTES + _encoded_length(MAX_PAYLOAD) + _encoded_length(_SIGNATURE_BYTES)
)


def _invalid() -> VerificationError:
    return VerificationError("invalid protected proof envelope")


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64(value: str, minimum: int, maximum: int) -> bytes:
    if not _BASE64URL.fullmatch(value) or len(value) > _encoded_length(maximum):
        raise _invalid()
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise _invalid() from None
    if not minimum <= len(decoded) <= maximum or _b64(decoded) != value:
        raise _invalid()
    return decoded


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise _invalid()
        result[key] = value
    return result


def encode_envelope(payload: bytes, proof: HybridProof) -> bytes:
    """Encode structurally valid evidence; this does not verify its signatures.

    The profile fixes component order and lengths. The decimal string preserves
    the full unsigned 64-bit epoch through consumers with narrower JSON numbers.
    """
    if (
        type(payload) is not bytes
        or not 0 < len(payload) <= MAX_PAYLOAD
        or not isinstance(proof, HybridProof)
        or type(proof.profile) is not str
        or proof.profile != PROFILE
        or type(proof.key_id) is not str
        or not _KEY_ID.fullmatch(proof.key_id)
        or type(proof.epoch) is not int
        or not 1 <= proof.epoch <= _MAX_EPOCH
        or type(proof.ed25519) is not bytes
        or len(proof.ed25519) != _ED_SIGNATURE_BYTES
        or type(proof.mldsa65) is not bytes
        or len(proof.mldsa65) != _PQ_SIGNATURE_BYTES
    ):
        raise _invalid()
    document = {
        "alg": proof.profile,
        "epoch": str(proof.epoch),
        "kid": proof.key_id,
        "payload": _b64(payload),
        "sig": _b64(proof.ed25519 + proof.mldsa65),
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii")


def decode_envelope(raw: bytes) -> tuple[bytes, HybridProof]:
    """Decode bounded, untrusted evidence without interpreting the payload.

    A successful decode is not verification. In particular, ``kid`` and ``epoch``
    must be compared with independently trusted keys by :func:`verify_envelope`.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_ENVELOPE_BYTES:
        raise _invalid()
    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError):
        raise _invalid() from None
    if (
        type(document) is not dict
        or set(document) != _FIELDS
        or not all(type(value) is str for value in document.values())
        or document["alg"] != PROFILE
        or not _KEY_ID.fullmatch(document["kid"])
        or not _EPOCH.fullmatch(document["epoch"])
    ):
        raise _invalid()
    epoch = int(document["epoch"])
    if epoch > _MAX_EPOCH:
        raise _invalid()
    payload = _unb64(document["payload"], 1, MAX_PAYLOAD)
    signature = _unb64(document["sig"], _SIGNATURE_BYTES, _SIGNATURE_BYTES)
    proof = HybridProof(
        PROFILE,
        document["kid"],
        epoch,
        signature[:_ED_SIGNATURE_BYTES],
        signature[_ED_SIGNATURE_BYTES:],
    )
    return payload, proof


def verify_envelope(keys: TrustedKeys, expected_purpose: str, raw: bytes) -> bytes:
    """Verify with caller-supplied trust and return the exact opaque payload.

    The caller applies its existing acceptance policy to these bytes before any
    operation. Neither a decoded field nor an identity-provider claim selects the
    trusted key pair, purpose or permission to execute.
    """
    payload, proof = decode_envelope(raw)
    verify_hybrid(keys, expected_purpose, payload, proof)
    return payload
