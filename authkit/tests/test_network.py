"""authkit.network: an app reads its sign-in settings from Charon and uses them only if they check
out against the network key it pins. Charon is a MockTransport serving documents signed here with
throwaway keys, in the shapes Charon signs (charon auth-mcp/src/catalog.rs, ledger.rs)."""

import base64
import json

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from authkit import ConfigError
from authkit.network import canonical_json, signin

NOW = 1_800_000_000
CHARON = "https://charon.example.com"
DID = "did:web:charon.example.com"
APP_URL = "https://gym.example.com"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def key_id(k: Ed25519PrivateKey) -> str:
    return "ed25519:" + b64(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def signed(k: Ed25519PrivateKey, doc: dict) -> dict:
    return {**doc, "signature": b64(k.sign(canonical_json(doc)))}


NETWORK, CATALOG, OTHER = (Ed25519PrivateKey.generate() for _ in range(3))


def delegation(**over) -> dict:
    doc = {
        "type": "montymi-key-delegation",
        "version": 1,
        "purpose": "connect-catalog",
        "network": "styx",
        "network_key": key_id(NETWORK),
        "did": DID,
        "log_key": key_id(CATALOG),
        "created": NOW - 100,
        "not_after": NOW + 10_000,
        "nonce": "n",
    }
    return signed(NETWORK, {**doc, **over})


def signin_doc(by=CATALOG, **over) -> dict:
    doc = {
        "type": "montymi-app-signin",
        "signin": 1,
        "network": DID,
        "domain": "example.com",
        "app": "gym",
        "url": APP_URL,
        "issuer": "https://styx.example.com",
        "client_id": "401891804661735353",
        "project_id": "401891800000000001",
        "org_id": "399474308096778169",
        "issued_at": NOW - 10,
        "expires_at": NOW + 86_400,
        "catalog_key": key_id(CATALOG),
    }
    return signed(by, {**doc, **over})


def charon(deleg=None, doc=None, status=200):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/catalog-delegation.json":
            return httpx.Response(200, json=deleg or delegation())
        if request.url.path == "/.well-known/montymi/apps/gym/signin":
            # The app always names its own address, so Charon can answer for one that isn't public.
            assert request.url.params.get("url") == APP_URL, request.url
            return httpx.Response(status, json=doc or signin_doc())
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle))


def look(http, **kw):
    """``signin`` for gym at APP_URL; ``issuer=None`` leaves the pinned default (Styx)."""
    args = {
        "app": "gym",
        "url": APP_URL,
        "network_key": key_id(NETWORK),
        "charon_url": CHARON,
        "http": http,
        "now": NOW,
        "issuer": "https://styx.example.com",
        **kw,
    }
    if args["issuer"] is None:
        del args["issuer"]
    return signin(**args)


def test_an_admitted_app_gets_its_ids():
    s = look(charon())
    assert (s.issuer, s.client_id, s.project_id, s.org_id) == (
        "https://styx.example.com",
        "401891804661735353",
        "401891800000000001",
        "399474308096778169",
    )
    # The app's address may be given with a trailing slash.
    assert look(charon(), url=APP_URL + "/").client_id == s.client_id


@pytest.mark.parametrize(
    ("http", "kw", "says"),
    [
        (charon(status=404), {}, "is 'gym' admitted"),
        # Not the pinned network key, or another catalog key: refused.
        (charon(), {"network_key": key_id(OTHER)}, "another network key"),
        (charon(deleg=delegation(purpose="request-approval")), {}, "not for the Connect catalog"),
        (charon(deleg=delegation(not_after=NOW - 1)), {}, "expired"),
        (charon(doc=signin_doc(by=OTHER)), {}, "signature does not match"),
        (charon(doc=signin_doc(catalog_key=key_id(OTHER))), {}, "another key"),
        # Someone else's document, or another kind of signed document.
        (charon(doc=signin_doc(app="chess")), {}, "for 'chess'"),
        (charon(doc=signin_doc(url="https://evil.example.com")), {}, "not this app's"),
        (charon(doc=signin_doc(type="montymi-connect-catalog")), {}, "not an app's sign-in"),
        (charon(doc=signin_doc(network="did:web:other")), {}, "another network"),
        (charon(doc=signin_doc(expires_at=NOW - 1)), {}, "expired"),
        (charon(doc=signin_doc(client_id="")), {}, "lacks an id"),
        (charon(doc=signin_doc(issuer="http://styx.example.com")), {}, "https"),
        # A validly signed document naming another identity provider: a leaked catalog key must
        # not be able to choose whose tokens the app believes.
        (charon(doc=signin_doc(issuer="https://evil.example.com")), {}, "not the pinned"),
        # Pinned by default: Styx, whatever the document says.
        (charon(), {"issuer": None}, "not the pinned"),
    ],
)
def test_anything_that_does_not_check_out_is_refused(http, kw, says):
    with pytest.raises(ConfigError, match=says):
        look(http, **kw)


def test_a_tampered_document_is_refused():
    doc = signin_doc()
    doc["client_id"] = "999999999999999999"  # changed after signing
    with pytest.raises(ConfigError, match="signature does not match"):
        look(charon(doc=doc))


def test_charon_unreachable_is_a_config_error():
    def down(request):
        raise httpx.ConnectError("down")

    with pytest.raises(ConfigError, match="could not reach Charon"):
        look(httpx.Client(transport=httpx.MockTransport(down)))


def test_the_document_matches_charons_canonical_form():
    # Sorted keys, no spaces, UTF-8 as is: the bytes Charon's ledger signs.
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()
    assert json.loads(canonical_json(signin_doc()))["type"] == "montymi-app-signin"
