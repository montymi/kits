"""The language contract, over the wire: grammar, check, and a run bound to a version and a key."""

from __future__ import annotations

import httpx

from langkit import conformance


def _bearer(idp, **kw):
    return {"authorization": f"Bearer {idp.gateway_token(**kw)}"}


def test_the_served_grammar_and_checks_keep_the_contract(app_url):
    grammar = httpx.get(f"{app_url}/styx/grammar", timeout=10).json()

    def check(sentence):
        return httpx.get(
            f"{app_url}/styx/check", params={"q": sentence}, timeout=10
        ).json()

    assert conformance.language_problems(grammar, check) == []
    assert conformance.guide_problems(grammar["guide"]) == []


def test_a_bad_sentence_is_refused_with_where_and_a_way_out(app_url):
    got = httpx.get(
        f"{app_url}/styx/check", params={"q": "frobnicate"}, timeout=10
    ).json()
    assert (
        got["ok"] is False
        and got["error"]["suggest"]
        and isinstance(got["error"]["at"], int)
    )


def test_run_wants_the_gateways_token(app_url, idp):
    body = {"q": "notes", "expect": "read", "canonical": "notes"}
    assert httpx.post(f"{app_url}/styx/run", json=body, timeout=10).status_code == 401
    other = _bearer(idp, client_id="some-other-client")
    assert (
        httpx.post(
            f"{app_url}/styx/run", json=body, headers=other, timeout=10
        ).status_code
        == 401
    )
    roleless = _bearer(idp, **{"urn:zitadel:iam:org:project:proj-reference:roles": {}})
    got = httpx.post(f"{app_url}/styx/run", json=body, headers=roleless, timeout=10)
    assert got.status_code == 403


def test_a_write_is_dry_run_first_bound_to_a_version_and_runs_once_per_key(
    app_url, idp
):
    headers = _bearer(idp, subject="gateway-user")
    run = lambda body: httpx.post(
        f"{app_url}/styx/run", json=body, headers=headers, timeout=10
    )
    sentence = 'add "from the assistant"'

    dry = run({"q": sentence, "expect": "write", "canonical": sentence, "dry": True})
    assert dry.status_code == 200 and dry.json()["dry"] is True
    version = dry.json()["version"]

    unbound = run({"q": sentence, "expect": "write", "canonical": sentence})
    assert unbound.status_code in (409, 428)  # a write needs the version a dry run gave

    ran = {
        "q": sentence,
        "expect": "write",
        "canonical": sentence,
        "version": version,
        "idempotency_key": "key-1",
    }
    first = run(ran)
    assert first.status_code == 200 and first.json().get("replayed") is not True
    again = run(ran)
    assert again.status_code == 200 and again.json()["replayed"] is True

    read = run({"q": "notes", "expect": "read", "canonical": "notes"}).json()
    assert [n["body"] for n in read["result"]["notes"]] == [
        "from the assistant"
    ]  # once, not twice


def test_post_check_matches_get_and_never_runs_the_write(app_url, idp):
    with httpx.Client(base_url=app_url, timeout=10) as client:
        for sentence in ['add "a private note"', "notes", "unknown"]:
            path = "/styx/check"
            post = client.post(path, json={"q": sentence})
            assert post.status_code == 200
            assert post.headers["cache-control"] == "no-store"
            assert post.json() == client.get(path, params={"q": sentence}).json()
        bad = client.post(path, json={"q": ["confidential"]})
        assert bad.status_code == 400
        assert bad.headers["cache-control"] == "no-store"
        assert "confidential" not in bad.text
        notes = client.post(
            "/styx/run",
            json={"q": "notes", "expect": "read"},
            headers=_bearer(idp, subject="body-check"),
        )
        assert notes.json()["result"]["notes"] == []
