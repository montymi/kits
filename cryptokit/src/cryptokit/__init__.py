"""Experimental protected-proof verification; not an IAM or authorization engine."""

from dataclasses import dataclass
from hashlib import sha384
import re

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey

PROFILE = "montymi-ed25519-mldsa65-prototype-v1"
MAX_PAYLOAD = 1024 * 1024
_KEY_DOMAIN = b"montymi.cryptokit.keypair.v1\x00"
_PURPOSE = re.compile(r"[a-z][a-z0-9.-]{0,63}", re.ASCII)


class VerificationError(Exception):
    """The protected proof cannot be accepted."""


def _valid_bytes(value: bytes, size: int) -> bool:
    return type(value) is bytes and len(value) == size


@dataclass(frozen=True)
class TrustedKeys:
    """Both keys and their epoch MUST come from an independently trusted registry."""

    ed25519: bytes
    mldsa65: bytes
    epoch: int

    def __post_init__(self) -> None:
        if not _valid_bytes(self.ed25519, 32) or not _valid_bytes(self.mldsa65, 1952):
            raise VerificationError("invalid public key encoding")
        if type(self.epoch) is not int or not 1 <= self.epoch < 2**64:
            raise VerificationError("invalid key epoch")

    @property
    def fingerprint(self) -> bytes:
        return sha384(_KEY_DOMAIN + self.ed25519 + self.mldsa65).digest()

    @property
    def key_id(self) -> str:
        return self.fingerprint.hex()


@dataclass(frozen=True)
class HybridProof:
    """Untrusted metadata and two raw signatures; never a source of trusted keys."""

    profile: str
    key_id: str
    epoch: int
    ed25519: bytes
    mldsa65: bytes


def transcript(keys: TrustedKeys, purpose: str, payload: bytes) -> bytes:
    """DSSE PAE of a fixed, versioned domain and exact caller-supplied payload bytes.

    The body is the 48-byte key-pair fingerprint, 8-byte unsigned big-endian epoch,
    and payload. The purpose names a specific operation/schema, not a generic JSON type.
    """
    if not isinstance(keys, TrustedKeys):
        raise VerificationError("trusted keys required")
    if type(purpose) is not str or not _PURPOSE.fullmatch(purpose):
        raise VerificationError("invalid purpose")
    if type(payload) is not bytes or not 0 < len(payload) <= MAX_PAYLOAD:
        raise VerificationError("invalid payload")
    domain = f"montymi.cryptokit/{PROFILE}/{purpose}".encode("ascii")
    body = keys.fingerprint + keys.epoch.to_bytes(8, "big") + payload
    return b" ".join((b"DSSEv1", str(len(domain)).encode("ascii"), domain,
                      str(len(body)).encode("ascii"), body))


def verify_hybrid(
    keys: TrustedKeys, purpose: str, payload: bytes, proof: HybridProof,
) -> None:
    """Return only when BOTH signatures verify with the explicitly trusted key pair.

    The caller must separately enforce enrollment, revocation, authorization,
    audience, expiry and replay prevention. There is no classical fallback.
    """
    message = transcript(keys, purpose, payload)
    if (
        not isinstance(proof, HybridProof)
        or proof.profile != PROFILE
        or proof.key_id != keys.key_id
        or type(proof.epoch) is not int
        or proof.epoch != keys.epoch
        or not _valid_bytes(proof.ed25519, 64)
        or not _valid_bytes(proof.mldsa65, 3309)
    ):
        raise VerificationError("invalid proof profile, key binding or signature encoding")
    try:
        Ed25519PublicKey.from_public_bytes(keys.ed25519).verify(proof.ed25519, message)
        MLDSA65PublicKey.from_public_bytes(keys.mldsa65).verify(proof.mldsa65, message)
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError):
        raise VerificationError("hybrid verification failed") from None
