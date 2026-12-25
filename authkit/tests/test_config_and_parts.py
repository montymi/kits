"""Configuration checks, the signed cookie, roles, discovery and the FastAPI helpers."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from conftest import ISSUER

from authkit import (
    ADMIN,
    PLAYER,
    ConfigError,
    Identity,
    Provider,
    discover,
    has_role,
    parse_roles,
    signed,
)


class TestConfig:
    def test_secrets_stay_out_of_repr(self, cfg):
        text = repr(cfg)

        assert "shh" not in text and "sssss" not in text

    def test_a_short_state_secret_is_refused(self, cfg):
        with pytest.raises(ConfigError):
            replace(cfg, state_secret=b"short")

    @pytest.mark.parametrize("field", ["client_id", "client_secret", "project_id", "app"])
    def test_required_fields(self, cfg, field):
        with pytest.raises(ConfigError):
            replace(cfg, **{field: " "})

    def test_a_public_client_has_no_secret_and_only_it(self, cfg):
        public = replace(cfg, token_auth="none", client_secret="")
        assert public.token_auth == "none"
        with pytest.raises(ConfigError):  # a secret that would never be sent
            replace(cfg, token_auth="none")
        for method in ("basic", "post"):
            with pytest.raises(ConfigError):
                replace(cfg, token_auth=method, client_secret="")
        with pytest.raises(ConfigError):
            replace(cfg, token_auth="private_key_jwt")

    def test_plain_http_is_only_for_localhost(self, cfg):
        with pytest.raises(ConfigError):
            replace(cfg, redirect_uri="http://chess.test/cb")
        assert replace(cfg, redirect_uri="http://localhost:5173/cb")

    def test_a_dot_localhost_name_is_local_too(self, cfg):
        # RFC 6761: *.localhost is loopback, as local test networks are named.
        assert replace(cfg, redirect_uri="http://net-b.localhost:8790/cb")
        for lookalike in ("http://localhost.evil.test/cb", "http://notlocalhost/cb"):
            with pytest.raises(ConfigError):
                replace(cfg, redirect_uri=lookalike)

    @pytest.mark.parametrize("algorithms", [(), ("none",), ("HS256",), ("RS256", "HS256")])
    def test_only_asymmetric_algorithms(self, cfg, algorithms):
        with pytest.raises(ConfigError):
            replace(cfg, algorithms=algorithms)

    def test_an_insecure_provider_is_refused(self):
        with pytest.raises(ConfigError):
            Provider(
                issuer="http://auth.example",
                authorization_endpoint="http://auth.example/a",
                token_endpoint="http://auth.example/t",
                jwks_uri="http://auth.example/k",
            )


def test_every_refusal_kind_has_one_message_and_one_action():
    from authkit import MESSAGES

    assert set(MESSAGES) == {"failed", "expired", "no_role", "removed"}
    for message in MESSAGES.values():
        assert set(message) == {"title", "body", "action"}
        assert "blitzy" not in " ".join(message.values()).lower()
    assert "Chess" in MESSAGES["no_role"]["title"].format(app="Chess")


class TestSigned:
    def test_round_trip(self):
        value = signed.sign(b"k" * 32, "p", {"a": 1}, 60)

        assert signed.unsign(b"k" * 32, "p", value) == {"a": 1}

    def test_another_purpose_or_key_fails(self):
        value = signed.sign(b"k" * 32, "p", {"a": 1}, 60)

        assert signed.unsign(b"k" * 32, "q", value) is None
        assert signed.unsign(b"j" * 32, "p", value) is None

    def test_expired_fails(self):
        value = signed.sign(b"k" * 32, "p", {"a": 1}, -1)

        assert signed.unsign(b"k" * 32, "p", value) is None


class TestRoles:
    def test_zitadel_shape_and_list_shape(self):
        assert parse_roles({"player": {"o": "d"}, "bogus": {}}) == {PLAYER}
        assert parse_roles(["admin", 3, "x"]) == {ADMIN}
        assert parse_roles("admin") == frozenset()
        assert parse_roles(None) == frozenset()

    def test_ranking(self):
        assert has_role({ADMIN}, PLAYER)
        assert not has_role({PLAYER}, ADMIN)
        assert not has_role(set(), PLAYER)
        with pytest.raises(ValueError):
            has_role({ADMIN}, "owner")


class TestDiscover:
    def _http(self, doc, status=200):
        return httpx.Client(
            transport=httpx.MockTransport(lambda _r: httpx.Response(status, json=doc))
        )

    def _doc(self, **overrides):
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
            "token_endpoint": f"{ISSUER}/oauth/v2/token",
            "jwks_uri": f"{ISSUER}/oauth/v2/keys",
            **overrides,
        }

    def test_reads_the_endpoints(self):
        provider = discover(ISSUER, http=self._http(self._doc()))

        assert provider.token_endpoint == f"{ISSUER}/oauth/v2/token"

    def test_another_issuer_is_refused(self):
        with pytest.raises(ConfigError):
            discover(ISSUER, http=self._http(self._doc(issuer="https://evil.test")))

    def test_an_unreachable_or_incomplete_document_is_refused(self):
        with pytest.raises(ConfigError):
            discover(ISSUER, http=self._http({}, status=500))
        with pytest.raises(ConfigError):
            discover(ISSUER, http=self._http({"issuer": ISSUER}))


class TestFastapi:
    @pytest.fixture
    def app(self):
        from fastapi import Depends, FastAPI

        from authkit.fastapi import require

        who: dict[str, Identity | None] = {"now": None}
        app = FastAPI()
        player = require(PLAYER, lambda _request: who["now"])
        admin = require(ADMIN, lambda _request: who["now"])

        @app.get("/health")
        def health():
            return {"ok": True}

        @app.get("/games")
        def games(identity: Identity = Depends(player)):
            return {"sub": identity.subject}

        @app.get("/admin")
        def admin_page(identity: Identity = Depends(admin)):
            return {"sub": identity.subject}

        @app.get("/forgot")
        def forgot():
            return {}

        app.state.who = who
        return app

    def test_require(self, app):
        from fastapi.testclient import TestClient

        client = TestClient(app)
        assert client.get("/games").status_code == 401
        app.state.who["now"] = Identity("u", frozenset({PLAYER}), None, None)
        assert client.get("/games").json() == {"sub": "u"}
        assert client.get("/admin").status_code == 403

    DOCS = {"/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"}

    def test_unguarded_routes_names_what_forgot_a_role(self, app):
        from authkit.fastapi import unguarded_routes

        missing = unguarded_routes(app, public={"/health"} | self.DOCS)

        assert missing == ["/forgot"]

    def test_routes_inside_included_routers_are_checked(self):
        from fastapi import APIRouter, Depends, FastAPI

        from authkit.fastapi import require, unguarded_routes

        player = require(PLAYER, lambda _request: None)
        inner = APIRouter()

        @inner.get("/deep")
        def deep():
            return {}

        guarded = APIRouter()

        @guarded.get("/games")
        def games(identity: Identity = Depends(player)):
            return {}

        @guarded.get("/forgot")
        def forgot():
            return {}

        by_router = APIRouter()

        @by_router.get("/all")
        def everything():
            return {}

        @guarded.websocket("/ws")
        async def socket(websocket):
            pass

        outer = APIRouter()
        outer.include_router(inner, prefix="/inner")
        app = FastAPI()
        app.include_router(guarded, prefix="/api")
        app.include_router(by_router, prefix="/guarded", dependencies=[Depends(player)])
        app.include_router(outer, prefix="/outer")

        missing = unguarded_routes(app, public=self.DOCS)

        assert missing == ["/api/forgot", "/api/ws", "/outer/inner/deep"]

    def test_an_entry_with_no_path_is_reported_not_skipped(self):
        from fastapi import FastAPI
        from starlette.routing import Host

        from authkit.fastapi import unguarded_routes

        app = FastAPI()
        app.router.routes.append(Host("admin.example.com", app=FastAPI()))

        assert unguarded_routes(app, public=self.DOCS) == ["<Host>"]
        assert unguarded_routes(app, public={*self.DOCS, "<Host>"}) == []

    def test_routes_without_dependencies_must_be_listed_as_public(self):
        from fastapi import FastAPI
        from fastapi.staticfiles import StaticFiles

        from authkit.fastapi import unguarded_routes

        app = FastAPI()
        app.mount("/static", StaticFiles(directory="."), name="static")

        assert unguarded_routes(app, public=set()) == sorted(["/static", *self.DOCS])
        assert unguarded_routes(app, public={"/static"} | self.DOCS) == []

    def test_an_unknown_role_is_refused_up_front(self):
        from authkit.fastapi import require

        with pytest.raises(ValueError):
            require("owner", lambda _request: None)


@pytest.mark.parametrize(
    "bad",
    [
        {"app": None},
        {"project_id": "*"},
        {"client_id": "a b"},
        {"org_id": " "},
        {"client_secret": None},
        {"state_secret": "a" * 64},
        {"redirect_uri": "https://name@chess.test/api/auth/callback"},
        {"redirect_uri": "https://chess.test/api/auth/callback#fragment"},
    ],
)
def test_registration_requires_real_ids_and_exact_callback(cfg, bad):
    with pytest.raises(ConfigError):
        replace(cfg, **bad)


def test_bad_discovery_issuer_is_rejected_before_contact():
    def unexpected(request):
        pytest.fail("invalid issuer reached the network")

    with (
        httpx.Client(transport=httpx.MockTransport(unexpected)) as client,
        pytest.raises(ConfigError),
    ):
        discover("http://provider.example", http=client)
