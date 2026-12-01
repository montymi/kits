"""An admitted app's sign-in settings, read from Charon instead of copied by hand.

When the owner approves an app's admission, Charon makes its project and its public sign-in client.
Charon then serves, at ``<charon>/.well-known/montymi/apps/<id>/signin``, a document naming them:
Styx's issuer, the client id, the project id and the players organization. All of it is public (a
client id is in every sign-in redirect, a project id in every token). It is signed so that nobody
can point the app at another client: the app checks it exactly as the gateway checks the Connect
catalog.

1. ``<charon>/catalog-delegation.json`` is a key delegation for ``connect-catalog``, signed by the
   network key the app pins (``network_key``, never taken from Charon), for Charon's DID, and
   current. It names the catalog key.
2. The sign-in document's ``type`` is ``montymi-app-signin``, checked before anything else; it
   names that catalog key and that DID, and its ``signature`` verifies with that key.
3. It is for this app (``app``) at this app's own address (``url``), and it has not expired.
4. It names the issuer the app pins (``issuer``: Styx for an owner's app, the default; Lethe,
   :data:`LETHE_ISSUER`, for a member's published app). The issuer decides
   whose tokens the app believes, and there is one per network, so it is pinned like the network
   key and never taken from the document: a leaked catalog key can point an app at another
   client, which must still exist in Styx, but never at another identity provider.

Only then are its ids used. Anything else raises :class:`ConfigError`, and the app keeps refusing
sign-in (and tries again later), never guessing.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from authkit.config import _require_https
from authkit.errors import ConfigError

SIGNIN_TYPE = "montymi-app-signin"
SIGNIN_FORMAT = 1
DELEGATION_TYPE = "montymi-key-delegation"
PURPOSE = "connect-catalog"
CLOCK_SKEW_S = 300
CHARON_URL = "https://charon.montymi.com"
STYX_ISSUER = "https://styx.montymi.com"
# A member's published app signs people in at the published instance, and pins it instead.
LETHE_ISSUER = "https://lethe.montymi.com"


@dataclass(frozen=True)
class Signin:
    """What Charon's signed document says this app signs in with."""

    issuer: str
    client_id: str
    project_id: str
    org_id: str
    expires_at: int


def canonical_json(obj: Any) -> bytes:
    """The bytes Charon signs: keys sorted at every level, no spaces, UTF-8 as is."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _public_key(key_id: Any) -> Ed25519PublicKey:
    if not isinstance(key_id, str) or not key_id.startswith("ed25519:"):
        raise ConfigError("not an ed25519 key")
    try:
        raw = _unb64(key_id.split(":", 1)[1])
    except ValueError:
        raise ConfigError("not an ed25519 key") from None
    if len(raw) != 32:
        raise ConfigError("not an ed25519 key")
    return Ed25519PublicKey.from_public_bytes(raw)


def check_signature(doc: Any, key_id: str) -> None:
    """``doc``'s signature, over the canonical JSON of every other field, verifies with
    ``key_id``."""
    if not isinstance(doc, dict) or not isinstance(doc.get("signature"), str):
        raise ConfigError("not signed")
    unsigned = {k: v for k, v in doc.items() if k != "signature"}
    try:
        _public_key(key_id).verify(_unb64(doc["signature"]), canonical_json(unsigned))
    except (ValueError, InvalidSignature):
        raise ConfigError("the signature does not match") from None


def did_web(url: str) -> str:
    """Charon's DID for its URL: did:web:<host>, with %3A<port> for a port."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return f"did:web:{host}" + (f"%3A{parts.port}" if parts.port else "")


def catalog_key(doc: Any, network_key: str, did: str, now: float) -> str:
    """The catalog key ``network_key`` certifies in delegation ``doc`` for ``did``, now."""
    if not isinstance(doc, dict) or doc.get("type") != DELEGATION_TYPE or doc.get("version") != 1:
        raise ConfigError("not a key delegation")
    if doc.get("purpose") != PURPOSE:
        raise ConfigError("the delegation is not for the Connect catalog")
    if doc.get("network_key") != network_key:
        raise ConfigError("the delegation is signed by another network key")
    check_signature(doc, network_key)
    if doc.get("did") != did:
        raise ConfigError("the delegation is for another DID")
    not_after, created = doc.get("not_after"), doc.get("created")
    if not isinstance(not_after, int) or now >= not_after:
        raise ConfigError("the delegation has expired")
    if not isinstance(created, int) or created > now + CLOCK_SKEW_S:
        raise ConfigError("the delegation is not valid yet")
    key = doc.get("log_key")  # the delegated key's field, whatever its purpose
    _public_key(key)
    if key == network_key:
        raise ConfigError("the catalog key is the network key")
    return key


def check_signin(
    doc: Any, key: str, did: str, app: str, url: str, now: float, issuer: str = STYX_ISSUER
) -> Signin:
    """The sign-in settings in ``doc`` if it is this app's, signed with ``key``, naming ``issuer``
    (module doc, 2 to 4)."""
    if not isinstance(doc, dict) or doc.get("type") != SIGNIN_TYPE:
        raise ConfigError("not an app's sign-in document")
    if doc.get("signin") != SIGNIN_FORMAT:
        raise ConfigError("a sign-in document format this authkit does not read")
    if doc.get("catalog_key") != key:
        raise ConfigError("signed by another key than the certified catalog key")
    check_signature(doc, key)
    if doc.get("network") != did:
        raise ConfigError("a sign-in document for another network")
    if doc.get("app") != app:
        raise ConfigError(f"a sign-in document for {doc.get('app')!r}, not {app!r}")
    if doc.get("url") != url.rstrip("/"):
        raise ConfigError(f"a sign-in document for {doc.get('url')!r}, not this app's {url!r}")
    issued, expires = doc.get("issued_at"), doc.get("expires_at")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (issued, expires)):
        raise ConfigError("no lifetime")
    if issued > now + CLOCK_SKEW_S:
        raise ConfigError("issued in the future")
    if now >= expires:
        raise ConfigError("expired")
    fields = {k: doc.get(k) for k in ("issuer", "client_id", "project_id", "org_id")}
    if not all(isinstance(v, str) and v.strip() for v in fields.values()):
        raise ConfigError("the sign-in document lacks an id")
    _require_https("issuer", fields["issuer"])
    if fields["issuer"].rstrip("/") != issuer.rstrip("/"):
        raise ConfigError(f"names issuer {fields['issuer']!r}, not the pinned {issuer!r}")
    return Signin(**fields, expires_at=expires)


def signin(
    app: str,
    url: str,
    network_key: str,
    *,
    charon_url: str = CHARON_URL,
    issuer: str = STYX_ISSUER,
    http: httpx.Client | None = None,
    now: float | None = None,
) -> Signin:
    """This app's sign-in settings from Charon, checked (module doc).

    Args:
        app: The app's id in the catalog (``"gym"``).
        url: The app's own address (``"https://gym.montymi.com"``): the document must name it.
        network_key: The network key, pinned in the app's settings (``ed25519:…``).
        issuer: The identity provider the app trusts, pinned (Styx by default).

    Raises:
        ConfigError: Charon has no sign-in for this app yet (not admitted, or 404), cannot be
            reached, or answers with anything that does not check out.
    """
    _require_https("charon_url", charon_url)
    _public_key(network_key)
    base = charon_url.rstrip("/")
    client = http or httpx.Client(timeout=10.0, follow_redirects=False)
    now = time.time() if now is None else now

    def get(path: str, params: dict[str, str] | None = None) -> Any:
        try:
            response = client.get(base + path, params=params)
        except httpx.HTTPError as exc:
            raise ConfigError(f"could not reach Charon at {base}") from exc
        if response.status_code == 404:
            raise ConfigError(f"Charon has no {path} (is {app!r} admitted?)")
        if response.status_code != 200:
            raise ConfigError(f"Charon answered {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError:
            raise ConfigError(f"Charon's {path} is not JSON") from None

    did = did_web(base)
    key = catalog_key(get("/catalog-delegation.json"), network_key, did, now)
    # Naming its own address is how an app that isn't public is found (Charon answers 404 to its
    # id alone).
    doc = get(f"/.well-known/montymi/apps/{app}/signin", {"url": url.rstrip("/")})
    return check_signin(doc, key, did, app, url, now, issuer)
