"""Identity.seal: the member's own icon, from the verified ID token."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from authkit import finish_login, renew, start_login
from authkit.seal import SEAL_CLAIM, parse_seal

SEAL = {"form": "shield", "colour": "ochre", "mark": "crescent"}


def _sign_in(cfg, idp):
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


@pytest.mark.parametrize(
    "claim",
    [
        None,
        "",
        7,
        ["shield", "ochre", "crescent"],
        "shield-ochre",
        "shield-ochre-crescent-x",
        "oval-ochre-crescent",
        "shield-pink-crescent",
        "shield-ochre-star",
        "Shield-ochre-crescent",
        "shield-ochre-crescent\n",
    ],
)
def test_anything_but_a_seal_styx_offers_is_none(claim):
    assert parse_seal(claim) is None


def test_it_comes_at_sign_in_and_again_on_renewal(cfg, idp):
    idp.extra = {SEAL_CLAIM: "shield-ochre-crescent"}
    identity = _sign_in(cfg, idp)
    assert identity.seal == SEAL

    idp.extra = {SEAL_CLAIM: "round-moss-wave"}
    renewed = renew(cfg, identity, http=idp.http, keys=idp.keys)
    assert renewed.seal == {"form": "round", "colour": "moss", "mark": "wave"}


def test_a_member_without_one_still_signs_in(cfg, idp):
    assert _sign_in(cfg, idp).seal is None


def test_the_package_carries_designkits_element():
    from pathlib import Path

    from authkit.seal import profile_seal_js

    source = Path(__file__).parents[2] / "designkit" / "element" / "profile-seal.js"
    assert profile_seal_js() == source.read_text(encoding="utf-8")
