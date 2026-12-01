"""authkit.network agrees with Charon on every signed sign-in example in vectors/signin.json
(written by charon auth-mcp/tests/signin_vectors.rs): it accepts exactly the ones marked accept.
Any other implementation of the checker (the template's TypeScript) runs the same file."""

import json
from pathlib import Path

import pytest

from authkit import ConfigError
from authkit.network import catalog_key, check_signin

V = json.loads((Path(__file__).parent / "vectors" / "signin.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", V["cases"], ids=[c["name"] for c in V["cases"]])
def test_each_example_is_accepted_or_refused_as_charon_says(case):
    key = catalog_key(V["delegation"], V["network_key"], V["did"], V["now"])

    def check():
        return check_signin(case["doc"], key, V["did"], V["app"], V["url"], V["now"], V["issuer"])

    if case["accept"]:
        assert check().client_id == case["doc"]["client_id"]
    else:
        with pytest.raises(ConfigError):
            check()
