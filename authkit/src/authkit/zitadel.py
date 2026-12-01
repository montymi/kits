"""Everything authkit knows about Zitadel in particular: its scope and claim names.

The rest of authkit, and every app, deals only in OIDC and in :class:`~authkit.flow.Identity`.
To move to another identity provider, replace this module (and its tests); nothing else
names Zitadel. Confirmed against Zitadel v4.20.3 on 2026-11-13.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

#: The organization a user belongs to.
ORG_CLAIM = "urn:zitadel:iam:user:resourceowner:id"
#: User metadata, as ``{key: base64url(value)}``, when the metadata scope was asked for.
METADATA_CLAIM = "urn:zitadel:iam:user:metadata"
METADATA_SCOPE = "urn:zitadel:iam:user:metadata"
#: The metadata key the `charonGoogleSub` action writes on every Google sign-in.
GOOGLE_SUB_KEY = "google_sub"


def roles_claim(project_id: str) -> str:
    """This project's roles, ``{role: {org id: org domain}}``; other projects' never count."""
    return f"urn:zitadel:iam:org:project:{project_id}:roles"


def scopes(project_id: str, org_id: str = "", *, metadata: bool = False) -> tuple[str, ...]:
    """What a sign-in asks for: who it is, a refresh token, this project's roles, and
    optionally the organization people sign in through and the user's metadata.

    Never ``email`` or ``profile``.
    """
    asked = (
        "openid",
        "offline_access",
        f"urn:zitadel:iam:org:project:id:{project_id}:aud",
        "urn:zitadel:iam:org:projects:roles",
    )
    if org_id:
        asked += (f"urn:zitadel:iam:org:id:{org_id}",)
    if metadata:
        asked += (METADATA_SCOPE,)
    return asked


def metadata_value(claims: dict[str, Any], key: str) -> str | None:
    """One metadata value as text, or ``None`` when absent or unreadable.

    Zitadel sends each value as unpadded base64url of the stored bytes. An action's
    ``appendMetadataRaw`` stores a string as-is; ``appendMetadata`` stores it JSON-encoded
    (with quotes); both are accepted.
    """
    metadata = claims.get(METADATA_CLAIM)
    if not isinstance(metadata, dict) or not isinstance(metadata.get(key), str):
        return None
    encoded = metadata[key]
    try:
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
    except (binascii.Error, ValueError):
        return None
    if raw.startswith('"'):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, str) or not raw or not raw.isprintable():
        return None
    return raw
