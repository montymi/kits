"""A declared API is discoverable and only a verified, checked call reaches it."""

import secrets
import time
from typing import Annotated

import jwt
import pytest
from authkit import AppConfig, Provider
from authkit.fastapi import unguarded_routes
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import StringConstraints

import langkit
from langkit.fastapi import StyxCaller, StyxRouter

ItemSlug = Annotated[str, StringConstraints(pattern=r"^[a-z]{1,40}$")]
ISSUER = "https://identity.example.com"
PROJECT = "inventory-project"
GATEWAY = "connect-client"
EXAMPLES = ["stock apples", "stock pears", "stock oranges"]
BODY = {"q": "stock apples", "expect": "read", "canonical": "stock apples"}


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def styx(signing_key):
    class Keys:
        def key_for(self, token):
            return signing_key.public_key()

    cfg = AppConfig(
        app="inventory",
        provider=Provider(ISSUER, f"{ISSUER}/authorize", f"{ISSUER}/token", f"{ISSUER}/keys"),
        client_id="inventory-client",
        client_secret=secrets.token_urlsafe(),
        redirect_uri="https://inventory.example.com/api/auth/callback",
        project_id=PROJECT,
        state_secret=b"test fixture" * 3,
    )
    return StyxRouter(
        "inventory",
        auth=cfg,
        gateway_clients=[GATEWAY],
        keys=Keys(),
        name="Inventory",
        describe="Look up stock for an item.",
    )


@pytest.fixture
def bearer(signing_key):
    def headers(**overrides):
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": [PROJECT],
            "sub": "user-1",
            "client_id": GATEWAY,
            "iat": now,
            "exp": now + 600,
            f"urn:zitadel:iam:org:project:{PROJECT}:roles": {"player": {"org": "players"}},
            **overrides,
        }
        return {"Authorization": "Bearer " + jwt.encode(claims, signing_key, algorithm="RS256")}

    return headers


@pytest.fixture
def inventory(styx):
    calls = []

    @styx.read("stock", examples=EXAMPLES)
    def stock(item: ItemSlug, caller: StyxCaller):
        """Read stock for an item."""
        calls.append((item, caller.subject, caller.client))
        return {"in_stock": 12}

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(styx.router)
    assert unguarded_routes(app, ["/styx/grammar", "/styx/check"]) == []
    with TestClient(app) as client:
        yield client, calls


def test_discover_check_and_run(inventory, bearer):
    client, calls = inventory
    spec = client.get("/styx/grammar").json()
    assert spec["examples"] == EXAMPLES
    assert spec["verbs"] == [
        {"word": "stock", "kind": "question", "effect": "read", "about": "Read stock for an item."}
    ]
    query = " stock   apples "
    checked = client.get("/styx/check", params={"q": query}).json()
    assert checked["canonical"] == "stock apples"
    assert [(token["text"], token["at"]) for token in checked["tokens"]] == [
        ("stock", 1),
        ("apples", 9),
    ]
    assert calls == []
    response = client.post("/styx/run", json={**BODY, "q": query}, headers=bearer())
    assert response.status_code == 200
    assert response.json()["capability"] == "inventory.stock"
    assert response.json()["result"] == {"in_stock": 12}
    assert calls == [("apples", "user-1", GATEWAY)]


def test_invalid_input_suggests_working_examples(inventory, bearer):
    client, calls = inventory
    query = "stock 123"
    checked = client.get("/styx/check", params={"q": query}).json()
    assert not checked["ok"]
    assert checked["error"]["at"] == 6
    assert checked["error"]["suggest"] == EXAMPLES
    response = client.post("/styx/run", json={"q": query, "expect": "read"}, headers=bearer())
    assert response.status_code == 200 and not response.json()["ok"]
    assert calls == []


@pytest.mark.parametrize("change", [{"expect": "write"}, {"canonical": "stock pears"}])
def test_changed_checked_request_does_not_execute(inventory, bearer, change):
    client, calls = inventory
    response = client.post("/styx/run", json={**BODY, **change}, headers=bearer())
    assert response.status_code == 409
    assert calls == []


def test_dry_run_does_not_execute(inventory, bearer):
    client, calls = inventory
    response = client.post("/styx/run", json={**BODY, "dry": True}, headers=bearer())
    assert response.status_code == 200 and response.json()["dry"] is True
    assert calls == []


def test_run_enforces_authkit_at_the_route(inventory, bearer):
    client, calls = inventory
    for headers, status in [
        ({}, 401),
        (bearer(aud=["other-app"]), 401),
        (bearer(client_id="other-client"), 401),
        (bearer(**{f"urn:zitadel:iam:org:project:{PROJECT}:roles": {}}), 403),
    ]:
        response = client.post("/styx/run", json=BODY, headers=headers)
        assert response.status_code == status
        if status == 401:
            assert response.headers["WWW-Authenticate"] == "Bearer"
    assert calls == []


def test_bad_examples_fail_before_mounting(styx):
    @styx.read("stock", examples=["stock apples", "stock pears", "stock 12"])
    def stock(item: ItemSlug, caller: StyxCaller):
        """Read stock for an item."""

    with pytest.raises(ValueError, match="Invalid example.*stock 12"):
        _ = styx.router


def test_reads_without_arguments_and_preserves_business_refusals(styx, bearer):
    @styx.read("status", examples=["status"])
    def status(caller: StyxCaller):
        """Read the caller's inventory status."""
        return {"owner": caller.subject}

    @styx.read("stock", examples=EXAMPLES)
    def stock(item: ItemSlug, caller: StyxCaller):
        """Read stock for an item the caller can access."""
        raise langkit.Refused(404, langkit.refused("Item unavailable. Choose another item.", 6))

    app = FastAPI()
    app.include_router(styx.router)
    with TestClient(app) as client:
        response = client.post(
            "/styx/run", json={"q": "status", "expect": "read"}, headers=bearer()
        )
        assert response.json()["result"] == {"owner": "user-1"}
        response = client.post("/styx/run", json=BODY, headers=bearer())
        assert response.status_code == 404
        assert response.json()["error"]["message"] == "Item unavailable. Choose another item."


def test_service_reads_are_explicit_and_keep_gateway_auth(styx, bearer):
    @styx.read("status", examples=["status"], services=True)
    def status(caller: StyxCaller):
        """Return inventory status."""
        return {"subject": caller.subject}

    @styx.read("stock", examples=EXAMPLES)
    def stock(item: ItemSlug, caller: StyxCaller):
        """Read stock."""
        return {"item": item}

    app = FastAPI()
    app.include_router(styx.router)
    with TestClient(app) as client:
        verbs = {v["word"]: v for v in client.get("/styx/grammar").json()["verbs"]}
        assert verbs["status"]["services"] is True
        assert "services" not in verbs["stock"]
        body = {"q": "status", "expect": "read"}
        assert client.post("/styx/run", json=body).status_code == 401
        response = client.post("/styx/run", json=body, headers=bearer(client_id="other"))
        assert response.status_code == 401
        assert client.post("/styx/run", json=body, headers=bearer()).json()["result"] == {
            "subject": "user-1"
        }


def test_body_check_matches_get_without_executing_or_caching(inventory):
    client, calls = inventory
    for q in [" stock   apples ", "unknown", "", "stock " + "a" * 513]:
        response = client.post("/styx/check", json={"q": q})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == client.get("/styx/check", params={"q": q}).json()
    assert calls == []


def test_body_check_requires_only_a_json_sentence_and_refuses_without_echo(inventory):
    client, calls = inventory
    for payload in [
        {"json": {}},
        {"json": {"q": 1}},
        {"json": {"q": "confidential", "extra": "field"}},
        {"json": ["confidential"]},
        {"content": b'{"q":"confidential"', "headers": {"content-type": "application/json"}},
        {"data": {"q": "confidential"}},
        {"params": {"q": "stock apples"}, "json": {"q": "confidential"}},
    ]:
        response = client.post("/styx/check", **payload)
        assert response.status_code == 400
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["ok"] is False
        assert "confidential" not in response.text
    assert calls == []
