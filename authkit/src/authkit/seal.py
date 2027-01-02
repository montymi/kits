"""The member's seal: the icon they drew on Styx, which every app's header shows.

Styx puts it in the ID token as one claim, ``form-colour-mark``, so an app asks for nothing
extra and learns nothing else. The lists are Styx's (hades ``docs/contracts/home-profile.md``)
and designkit's ``ProfileSeal`` draws the same ones: change them in all three places.
"""

from __future__ import annotations

from importlib.resources import files
from typing import Any

SEAL_CLAIM = "urn:montymi:seal"
_FORMS = frozenset({"round", "square", "diamond", "shield"})
_COLOURS = frozenset({"moss", "ember", "ink", "iris", "ochre", "slate"})
_MARKS = frozenset({"wave", "horizon", "compass", "key", "knot", "crescent"})


def parse_seal(claim: Any) -> dict[str, str] | None:
    """``{"form", "colour", "mark"}`` from the claim, or ``None`` when it is not a seal."""
    parts = claim.split("-") if isinstance(claim, str) else []
    if len(parts) != 3:
        return None
    form, colour, mark = parts
    if form not in _FORMS or colour not in _COLOURS or mark not in _MARKS:
        return None
    return {"form": form, "colour": colour, "mark": mark}


def format_seal(seal: dict[str, str]) -> str:
    """The claim's form of a seal :func:`parse_seal` returned."""
    return f"{seal['form']}-{seal['colour']}-{seal['mark']}"


def profile_seal_js() -> str:
    """designkit's ``<profile-seal>`` element, for an app that serves its page without npm.

    Serve it as ``text/javascript`` and load it as a module. The package carries the file so
    these apps get it by the version and hash they already pin, not as a copy of their own.
    """
    return files("authkit").joinpath("profile-seal.js").read_text(encoding="utf-8")
