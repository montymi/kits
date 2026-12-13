"""No route is public by accident: every one is guarded by a role check or listed here on purpose."""

from __future__ import annotations

from authkit.fastapi import unguarded_routes
from reference_app.app import app

PUBLIC = {
    "",  # the built page, mounted at /: static files, no one's data
    "/health",
    "/.well-known/montymi/kits.json",  # what Hades reads: the kits that run
    "/styx/grammar",  # the language, described: no data
    "/styx/check",  # a sentence read back: no data
    # Sign-in itself, each on purpose:
    "/api/auth/me",
    "/api/auth/start",
    "/api/auth/callback",
    "/api/auth/logout",
    "/api/auth/backchannel-logout",  # its credential is the signed logout notice
}


def test_every_route_is_guarded_or_listed_public():
    assert unguarded_routes(app, PUBLIC) == []
