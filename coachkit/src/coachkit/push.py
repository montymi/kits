"""Web Push, sent from here: a payload encrypted for one browser (RFC 8291, aes128gcm) and the
VAPID signature that says this server sent it (RFC 8292).

Built on what the backend already has (``cryptography`` and PyJWT), so a reminder needs no new
dependency. The server's key is one P-256 private key, ``CHESS_AI_VAPID_PRIVATE_KEY``, as the
base64url of its 32-byte secret; :func:`new_key` makes one.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

RECORD_SIZE = 4096
# How long a push service keeps a reminder for a browser that is offline: a day, since a
# reminder for today means nothing tomorrow.
TTL_S = 24 * 3600


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def _hkdf(salt: bytes, info: bytes, length: int, ikm: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(
    payload: bytes,
    p256dh: str,
    auth: str,
    *,
    server_key: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """``payload`` as an aes128gcm body for the browser whose subscription holds ``p256dh`` and
    ``auth``. ``server_key`` and ``salt`` are fresh each time; they are parameters only so the
    RFC's own worked example can be checked."""
    ua_public = b64url_decode(p256dh)
    secret = b64url_decode(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = _point(server_key.public_key())
    shared = server_key.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    )
    ikm = _hkdf(secret, b"WebPush: info\x00" + ua_public + as_public, 32, shared)
    cek = _hkdf(salt, b"Content-Encoding: aes128gcm\x00", 16, ikm)
    nonce = _hkdf(salt, b"Content-Encoding: nonce\x00", 12, ikm)
    # One record: the payload, then the last-record delimiter.
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public + body


@dataclass(frozen=True)
class Vapid:
    """The server's push key and who to contact about it (a mailto: or https: URL)."""

    key: ec.EllipticCurvePrivateKey
    subject: str

    @classmethod
    def from_secret(cls, secret: str, subject: str) -> Vapid:
        value = int.from_bytes(b64url_decode(secret), "big")
        return cls(ec.derive_private_key(value, ec.SECP256R1()), subject)

    @property
    def public_key(self) -> str:
        """The applicationServerKey a browser subscribes with."""
        return b64url(_point(self.key.public_key()))

    def headers(self, endpoint: str, *, now: float | None = None) -> dict[str, str]:
        """The Authorization header for one push to ``endpoint``'s service."""
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int((time.time() if now is None else now) + 12 * 3600),
            "sub": self.subject,
        }
        token = jwt.encode(claims, self.key, algorithm="ES256")
        return {"Authorization": f"vapid t={token}, k={self.public_key}"}


def new_key() -> str:
    """A fresh server key, as ``CHESS_AI_VAPID_PRIVATE_KEY`` wants it."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64url(key.private_numbers().private_value.to_bytes(32, "big"))


if __name__ == "__main__":  # python -m coachkit.push: print a new key
    print(new_key())
