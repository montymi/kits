"""What Hades reads daily to judge an app against the network's floor: the kits that run."""

from __future__ import annotations

from importlib.metadata import version

import httpx


def test_it_serves_the_versions_that_are_running_without_sign_in(app_url):
    got = httpx.get(f"{app_url}/.well-known/montymi/kits.json", timeout=10)
    assert got.status_code == 200
    doc = got.json()
    assert doc["montymi"] == 1
    # What is installed where the server runs: this suite shares its environment.
    assert doc["kits"]["authkit"] == version("montymi-authkit")
    assert doc["kits"]["langkit"] == version("montymi-langkit")
    assert doc["kits"]["coachkit"] == version("montymi-coachkit")
