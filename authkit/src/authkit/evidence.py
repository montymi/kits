"""Non-secret runtime reports and shared digest rules. Reports are claims, not receipts.

Only an independently authorized operator can compare provider/image observations with
reviewed inputs and attested CI. Applications never gain admission by serving this report.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from authkit.config import AppConfig
from authkit.digests import canonical, digest, tree_digest


def _origin(url: str) -> str:
    p = urlsplit(url)
    if (
        p.scheme != "https"
        or not p.hostname
        or p.username
        or p.password
        or p.path not in ("", "/")
        or p.query
        or p.fragment
    ):
        raise ValueError("expected an exact HTTPS origin")
    return url.rstrip("/")


def public_configuration(
    config: AppConfig,
    *,
    gateway_clients: list[str],
    required_roles: list[str],
    logout_redirects: list[str],
    backchannel_logout: str,
    secret_versions: dict[str, str],
) -> dict:
    """Select effective public settings explicitly; never serialize AppConfig or env.

    Secret references must name immutable versions (for example ``vault:version-id``).
    Secret values, refresh tokens and arbitrary environment fields are never accepted.
    """
    needs_client_secret = config.token_auth != "none"  # noqa: S105 -- public auth method
    expected = {"state_secret"} | ({"client_secret"} if needs_client_secret else set())
    if (
        set(secret_versions) != expected
        or not all(
            isinstance(v, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9._/-]{1,128}", v)
            for v in secret_versions.values()
        )
        or config.client_secret in secret_versions.values()
        or config.state_secret.decode(errors="replace") in secret_versions.values()
    ):
        raise ValueError("expected immutable secret version references")
    if not all(
        isinstance(v, list)
        and len(v) <= 32
        and len(set(v)) == len(v)
        and all(isinstance(x, str) and 0 < len(x) <= 256 for x in v)
        for v in (gateway_clients, required_roles, logout_redirects)
    ):
        raise ValueError("invalid public access settings")
    for url in [*logout_redirects, backchannel_logout]:
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.fragment:
            raise ValueError("expected an exact logout URL")
    return {
        "app": config.app,
        "issuer": config.provider.issuer,
        "authorization_endpoint": config.provider.authorization_endpoint,
        "token_endpoint": config.provider.token_endpoint,
        "jwks_uri": config.provider.jwks_uri,
        "end_session_endpoint": config.provider.end_session_endpoint,
        "client_id": config.client_id,
        "project_id": config.project_id,
        "org_id": config.org_id,
        "redirect_uri": config.redirect_uri,
        "token_auth": config.token_auth,
        "roles_claim": config.roles_claim,
        "algorithms": list(config.algorithms),
        "leeway_s": config.leeway_s,
        "google_sub": config.google_sub,
        "gateway_clients": sorted(gateway_clients),
        "required_roles": sorted(required_roles),
        "logout_redirects": sorted(logout_redirects),
        "backchannel_logout": backchannel_logout,
        "secret_versions": dict(secret_versions),
    }


@dataclass(frozen=True)
class RuntimeReport:
    """Bounded, non-secret app claims. Not operator provenance or admission authority."""

    _body: bytes

    def document(self) -> dict:
        return json.loads(self._body)


def runtime_report(
    *,
    revision: str,
    origin: str,
    config: AppConfig,
    package_root: Path,
    gateway_clients: list[str],
    required_roles: list[str],
    logout_redirects: list[str],
    backchannel_logout: str,
    secret_versions: dict[str, str],
) -> RuntimeReport:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected an exact source revision")
    settings = public_configuration(
        config,
        gateway_clients=gateway_clients,
        required_roles=required_roles,
        logout_redirects=logout_redirects,
        backchannel_logout=backchannel_logout,
        secret_versions=secret_versions,
    )
    body = canonical(
        {
            "format": 1,
            "kind": "runtime-report",
            "revision": revision,
            "origin": _origin(origin),
            "authkit": tree_digest(package_root),
            "config": digest(canonical(settings)),
            "effective": settings,
        }
    )
    if len(body) > 32768:
        raise ValueError("runtime report exceeds limits")
    return RuntimeReport(body)
