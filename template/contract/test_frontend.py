"""The design kit, as an app ships it: the built page, over HTTP, beside the real API.

Unit tests of a kit's components pass whether or not an app's build can use them. These check what
only a build shows: that Tailwind was told to read the kit (or its classes ship unstyled), that the
tokens and the preset resolved from the installed package, and that the page is served.
"""

from __future__ import annotations

import re

import httpx
import pytest
from conftest import FRONTEND

# Utilities a class scan finds by name: a word-ish prefix and a token, nothing arbitrary.
UTILITY = re.compile(
    r"^(?:bg|text|border|rounded|px|py|p|gap|space-y|space-x|font|leading)-[a-z0-9-]+$"
)


def _kit_source(kit: str) -> str:
    """The installed package's own components, as the app's build sees them."""
    src = FRONTEND / "node_modules" / "@montymi" / kit / "src"
    assert src.is_dir(), f"{kit} is not installed in the frontend"
    return "".join(p.read_text() for p in sorted(src.rglob("*.tsx")))


def _classes(source: str) -> set[str]:
    found: set[str] = set()
    for literal in re.findall(r'className=(?:"([^"]*)"|\{`([^`]*)`\})', source):
        for text in literal:
            found |= {c for c in re.split(r"[\s]+", text) if UTILITY.match(c)}
    return found


def _css(app_url: str) -> str:
    page = httpx.get(f"{app_url}/", timeout=10)
    href = re.search(r'href="(/assets/[^"]+\.css)"', page.text)
    assert href, f"the page links no stylesheet:\n{page.text}"
    sheet = httpx.get(f"{app_url}{href.group(1)}", timeout=10)
    assert sheet.status_code == 200
    return sheet.text


def test_the_built_page_is_served_with_its_script_and_stylesheet(
    app_url, built_frontend
):
    page = httpx.get(f"{app_url}/", timeout=10)
    assert page.status_code == 200 and 'id="root"' in page.text
    for asset in re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text):
        assert httpx.get(f"{app_url}{asset}", timeout=10).status_code == 200, asset


def test_the_api_is_not_shadowed_by_the_page(app_url, built_frontend):
    assert httpx.get(f"{app_url}/api/auth/me", timeout=10).json()["signed_in"] is False
    assert httpx.get(f"{app_url}/health", timeout=10).json()["status"] == "ok"
    assert httpx.get(f"{app_url}/styx/grammar", timeout=10).json()["verbs"]


def test_the_kits_tokens_and_buttons_came_from_the_installed_package(
    app_url, built_frontend
):
    css = _css(app_url)
    for needle in ("--c-ink", "--c-raised", ".btn-primary", ".btn-secondary"):
        assert needle in css, f"{needle} is not in the built stylesheet"


@pytest.mark.parametrize("kit", ["designkit", "coachkit"])
def test_tailwind_read_the_kit_so_its_own_classes_are_not_shipped_unstyled(
    app_url, built_frontend, kit
):
    """Classes spelled only inside a kit's components exist in the CSS iff the app's Tailwind
    `content` lists the package: the one wiring mistake nothing else notices."""
    ours = "".join(p.read_text() for p in (FRONTEND / "src").rglob("*.tsx"))
    others = "".join(_kit_source(k) for k in ("designkit", "coachkit") if k != kit)
    only_the_kit = sorted(
        _classes(_kit_source(kit)) - _classes(ours) - _classes(others)
    )
    assert len(only_the_kit) >= 3, (
        f"too few {kit}-only classes to mean anything: {only_the_kit}"
    )
    css = _css(app_url)
    absent = [c for c in only_the_kit if f".{c}" not in css]
    assert absent == [], f"{kit}'s classes missing from the built CSS: {absent}"


def test_the_page_script_carries_the_kits_components(app_url, built_frontend):
    page = httpx.get(f"{app_url}/", timeout=10).text
    script = re.search(r'src="(/assets/[^"]+\.js)"', page)
    assert script
    js = httpx.get(f"{app_url}{script.group(1)}", timeout=10).text
    assert "btn btn-" in js  # designkit's Button, bundled from the package
    assert "today-plan" in js  # coachkit's DayCard, bundled from its package
