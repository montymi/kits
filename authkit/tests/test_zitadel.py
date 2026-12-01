"""The Zitadel module, Identity.google_sub, and that nothing else names Zitadel."""

from __future__ import annotations

import base64
import json
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from authkit import finish_login, renew, start_login, zitadel

SUB = "112233445566778899001"


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _metadata(**values: str) -> dict:
    return {zitadel.METADATA_CLAIM: values}


class TestMetadataValue:
    def test_a_raw_value(self):
        claims = _metadata(google_sub=_b64(SUB.encode()))

        assert zitadel.metadata_value(claims, "google_sub") == SUB

    def test_a_json_encoded_value_from_append_metadata(self):
        claims = _metadata(google_sub=_b64(json.dumps(SUB).encode()))

        assert zitadel.metadata_value(claims, "google_sub") == SUB

    @pytest.mark.parametrize(
        "claims",
        [
            {},
            {zitadel.METADATA_CLAIM: "not-a-map"},
            _metadata(other=_b64(b"x")),
            _metadata(google_sub="%%%not base64%%%"),
            _metadata(google_sub=_b64(b"\xff\xfe")),
            _metadata(google_sub=_b64(b'"unterminated')),
            _metadata(google_sub=_b64(b"")),
            _metadata(google_sub=_b64(b"line\nbreak")),
        ],
        ids=[
            "absent",
            "not-a-map",
            "other-key",
            "not-base64",
            "not-utf8",
            "bad-json",
            "empty",
            "control",
        ],
    )
    def test_anything_else_is_none(self, claims):
        assert zitadel.metadata_value(claims, "google_sub") is None


class TestScopes:
    def test_metadata_is_asked_for_only_when_wanted(self, cfg):
        assert zitadel.METADATA_SCOPE not in cfg.scopes
        assert zitadel.METADATA_SCOPE in replace(cfg, google_sub=True).scopes

    def test_never_email_or_profile(self, cfg):
        wanted = replace(cfg, google_sub=True, org_id="org-players").scopes

        assert not {"email", "profile"} & set(wanted)


class TestGoogleSub:
    def _sign_in(self, cfg, idp):
        started = start_login(cfg)
        query = {k: v[0] for k, v in parse_qs(urlsplit(started.url).query).items()}
        idp.sent_nonce = query["nonce"]
        return finish_login(
            cfg,
            cookie=started.cookie,
            code="c",
            state=query["state"],
            http=idp.http,
            keys=idp.keys,
        ).identity

    def test_comes_from_the_verified_token_when_asked_for(self, cfg, idp):
        idp.extra = _metadata(google_sub=_b64(SUB.encode()))

        identity = self._sign_in(replace(cfg, google_sub=True), idp)

        assert identity.google_sub == SUB

    def test_is_left_out_unless_asked_for(self, cfg, idp):
        idp.extra = _metadata(google_sub=_b64(SUB.encode()))

        assert self._sign_in(cfg, idp).google_sub is None

    def test_is_none_when_the_token_has_none(self, cfg, idp):
        assert self._sign_in(replace(cfg, google_sub=True), idp).google_sub is None

    def test_is_read_again_on_renewal(self, cfg, idp):
        cfg = replace(cfg, google_sub=True)
        idp.extra = _metadata(google_sub=_b64(SUB.encode()))
        identity = self._sign_in(cfg, idp)

        assert renew(cfg, identity, http=idp.http, keys=idp.keys).google_sub == SUB


def test_only_the_zitadel_module_names_zitadel():
    package = Path(zitadel.__file__).parent
    leaks = [
        path.name
        for path in package.glob("*.py")
        if path.name != "zitadel.py" and "urn:zitadel" in path.read_text()
    ]

    assert leaks == []
