"""Small, expiring, HMAC-signed values for cookies.

The login cookie carries the sign-in's ``state``, ``nonce`` and PKCE verifier, so no app
needs a table for half-finished sign-ins. It is signed, not encrypted: the browser that
holds it may read it (it is HttpOnly, so page scripts cannot), but cannot change it, and
it is useless anywhere but at this app's callback.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(secret: bytes, purpose: str, body: str) -> str:
    message = f"{purpose}\x00{body}".encode()
    return _b64(hmac.new(secret, message, hashlib.sha256).digest())


def sign(secret: bytes, purpose: str, data: dict[str, Any], ttl_s: int) -> str:
    """Seal ``data`` for ``purpose``, valid for ``ttl_s`` seconds."""
    body = _b64(json.dumps({"d": data, "exp": int(time.time()) + ttl_s}).encode())
    return f"{body}.{_mac(secret, purpose, body)}"


def unsign(secret: bytes, purpose: str, value: str | None) -> dict[str, Any] | None:
    """The data sealed by :func:`sign` for this purpose, or ``None`` if altered or expired."""
    if not value or value.count(".") != 1:
        return None
    body, mac = value.split(".")
    if not hmac.compare_digest(mac, _mac(secret, purpose, body)):
        return None
    try:
        sealed = json.loads(_unb64(body))
    except ValueError:
        return None
    if not isinstance(sealed, dict) or not isinstance(sealed.get("d"), dict):
        return None
    if not isinstance(sealed.get("exp"), int) or sealed["exp"] < time.time():
        return None
    return sealed["d"]
