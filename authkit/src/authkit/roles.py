"""The two roles every app knows, and how a token's roles claim becomes a set of them.

Roles are coarse on purpose: the auth service says *whether* someone may use an app;
the app decides what they may do in it. ``admin`` includes everything ``player`` may do.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

PLAYER = "player"
ADMIN = "admin"
_RANK = {PLAYER: 1, ADMIN: 2}


def parse_roles(claim: Any) -> frozenset[str]:
    """The known roles in a roles claim.

    Zitadel sends ``{"player": {"<org id>": "<org domain>"}}``; a plain list of names is
    accepted too. Anything else, and any role name this kit does not know, is ignored.
    """
    names: Iterable[Any]
    if isinstance(claim, dict):
        names = claim.keys()
    elif isinstance(claim, list | tuple):
        names = claim
    else:
        return frozenset()
    return frozenset(name for name in names if isinstance(name, str) and name in _RANK)


def has_role(roles: Iterable[str], needed: str) -> bool:
    """Whether ``roles`` include ``needed`` or a role above it."""
    if needed not in _RANK:
        raise ValueError(f"unknown role {needed!r}")
    return any(_RANK.get(role, 0) >= _RANK[needed] for role in roles)
