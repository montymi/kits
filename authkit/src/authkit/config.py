"""What an app tells authkit about itself and the auth service it signs in with."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from authkit import zitadel
from authkit.errors import ConfigError

MIN_SECRET_BYTES = 32
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _require_https(name: str, url: str) -> None:
    if not isinstance(url, str) or re.search(r"[\\\s#]", url):
        raise ConfigError(f"{name} must be an exact URL without fragments")
    try:
        parts = urlsplit(url)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.port == 0
            or "*" in parts.hostname
        ):
            raise ValueError
    except ValueError:
        raise ConfigError(f"{name} must have a valid host and no credentials") from None
    if parts.scheme == "https" and parts.netloc:
        return
    host = parts.hostname or ""
    # *.localhost is loopback by definition (RFC 6761), as local test networks are named.
    if parts.scheme == "http" and (host in _LOCAL_HOSTS or host.endswith(".localhost")):
        return
    raise ConfigError(f"{name} must be an https URL (http only for localhost)")


@dataclass(frozen=True)
class Provider:
    """The auth service's OIDC endpoints, normally read from its discovery document."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str = ""

    def __post_init__(self) -> None:
        for name in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
            _require_https(name, getattr(self, name))


@dataclass(frozen=True)
class AppConfig:
    """One app's registration with the auth service.

    Attributes:
        app: Short name of the app, used in logs (``"chess"``).
        provider: The auth service's endpoints.
        client_id: This app's OIDC client id; tokens must be issued to it.
        client_secret: This app's client secret, used only on the back channel. Empty for a
            public client (``token_auth="none"``), and only then.
        redirect_uri: The callback registered for this app.
        project_id: The Zitadel project holding this app's roles.
        state_secret: At least 32 random bytes that sign the login cookie. Not the
            client secret: rotating one must not require rotating the other.
        token_auth: How the client authenticates at the token endpoint, ``"basic"``,
            ``"post"`` or ``"none"``; must match the app's settings in the auth service.
            ``"none"`` is a public client with no secret, such as the one Charon makes for a
            member's published app: it sends its ``client_id`` alone, and PKCE (which every
            sign-in uses) is what binds the code to this browser's sign-in.
        roles_claim: The claim holding this app's roles. Defaults to Zitadel's
            project-specific roles claim, so a role in another app's project never
            counts here.
        org_id: The Zitadel organization people sign in through (``players``). Sent as a
            scope so the sign-in page uses that organization's settings and its Google
            sign-in; without it Zitadel looks for Google at the instance level.
        google_sub: Also ask for the player's Google ``sub`` (``Identity.google_sub``), to
            link a returning player to their account from before Charon. Migration only.
    """

    app: str
    provider: Provider
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    project_id: str
    state_secret: bytes = field(repr=False)
    token_auth: str = "basic"  # noqa: S105 -- a method name, not a secret
    roles_claim: str = ""
    algorithms: tuple[str, ...] = ("RS256",)
    leeway_s: int = 30
    org_id: str = ""
    google_sub: bool = False

    def __post_init__(self) -> None:
        for name in ("app", "client_id", "project_id", "org_id"):
            value = getattr(self, name)
            if name == "org_id" and value == "":
                continue  # issuers without organizations
            if not isinstance(value, str) or not re.fullmatch(r"[^*\s]+", value):
                raise ConfigError(f"{name} must be an exact identifier")
        if self.token_auth not in ("basic", "post", "none"):
            raise ConfigError("token_auth must be 'basic', 'post' or 'none'")
        if self.token_auth == "none":  # noqa: S105 -- a method name, not a secret
            # A secret that would never be sent is a misconfiguration, not a public client.
            if self.client_secret:
                raise ConfigError("a public client (token_auth='none') has no client_secret")
        elif not isinstance(self.client_secret, str) or not self.client_secret.strip():
            raise ConfigError("client_secret is required (or token_auth='none')")
        _require_https("redirect_uri", self.redirect_uri)
        if not isinstance(self.state_secret, bytes) or len(self.state_secret) < MIN_SECRET_BYTES:
            raise ConfigError(f"state_secret must be at least {MIN_SECRET_BYTES} bytes")
        if not self.algorithms or any(
            a.lower() == "none" or a.startswith("HS") for a in self.algorithms
        ):
            raise ConfigError("algorithms must be asymmetric signature algorithms")
        if not self.roles_claim:
            object.__setattr__(self, "roles_claim", zitadel.roles_claim(self.project_id))

    @property
    def scopes(self) -> tuple[str, ...]:
        """What every sign-in asks for (see :func:`authkit.zitadel.scopes`): never an email."""
        return zitadel.scopes(self.project_id, self.org_id, metadata=self.google_sub)


def discover(issuer: str, *, http: httpx.Client | None = None) -> Provider:
    """Read the auth service's endpoints from its discovery document.

    Raises:
        ConfigError: If the document cannot be read, or names a different issuer.
    """
    _require_https("issuer", issuer)
    if "?" in issuer:
        raise ConfigError("issuer cannot include a query")
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    client = http or httpx.Client(timeout=10.0)
    try:
        response = client.get(url)
        response.raise_for_status()
        doc = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ConfigError(f"could not read {url}") from exc
    if doc.get("issuer") != issuer.rstrip("/") and doc.get("issuer") != issuer:
        raise ConfigError(f"discovery names issuer {doc.get('issuer')!r}, expected {issuer!r}")
    try:
        return Provider(
            issuer=doc["issuer"],
            authorization_endpoint=doc["authorization_endpoint"],
            token_endpoint=doc["token_endpoint"],
            jwks_uri=doc["jwks_uri"],
            end_session_endpoint=doc.get("end_session_endpoint", ""),
        )
    except KeyError as exc:
        raise ConfigError(f"discovery document lacks {exc}") from exc
