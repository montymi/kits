"""authkit: how every app signs people in through the central auth service.

The one way an app authenticates. It asks only for an opaque subject and this app's
roles (never an email), refuses anyone without a role here, and re-checks the role on
every renewal so a removal takes effect within minutes.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

from authkit.bearer import Bearer, verify_access_token
from authkit.config import AppConfig, Provider, discover
from authkit.errors import MESSAGES, ConfigError, NotPermitted, SignInFailed, Unavailable
from authkit.flow import (
    LOGIN_TTL_S,
    RENEW_AFTER_S,
    Identity,
    LoginStart,
    LogoutNotice,
    SignedIn,
    confirm_access,
    finish_login,
    logout_notice,
    renew,
    safe_return_to,
    start_login,
)
from authkit.roles import ADMIN, PLAYER, has_role, parse_roles

try:
    # The installed release (montymi-authkit), which an app reports so the network can check it
    # against the security floor (SECURITY.md). None for a vendored copy.
    __version__: str | None = _version("montymi-authkit")
except PackageNotFoundError:
    __version__ = None

__all__ = [
    "__version__",
    "ADMIN",
    "LOGIN_TTL_S",
    "MESSAGES",
    "PLAYER",
    "RENEW_AFTER_S",
    "AppConfig",
    "Bearer",
    "ConfigError",
    "Identity",
    "LoginStart",
    "LogoutNotice",
    "NotPermitted",
    "Provider",
    "SignInFailed",
    "SignedIn",
    "Unavailable",
    "confirm_access",
    "discover",
    "finish_login",
    "has_role",
    "logout_notice",
    "parse_roles",
    "renew",
    "safe_return_to",
    "start_login",
    "verify_access_token",
]
