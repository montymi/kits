"""Errors. Messages are generic on purpose: the reason is logged, never shown to a player."""

from __future__ import annotations


class ConfigError(Exception):
    """The app's authkit configuration is unusable. Raised at startup, never per request."""


class SignInFailed(Exception):
    """A sign-in, renewal or logout notice did not check out. Treat as signed out.

    ``reason`` is for logs. ``kind`` is for the person, so the app can say what happened
    and what to do (see :data:`MESSAGES`): ``"failed"`` (try again), ``"expired"`` (the
    sign-in took too long or the session ran out: sign in again), ``"no_role"`` (this
    account has no access here: use another account), ``"removed"`` (access was taken
    away during a session).
    """

    kind = "failed"

    def __init__(self, reason: str = "sign-in failed", *, kind: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        if kind is not None:
            self.kind = kind


class NotPermitted(SignInFailed):
    """The person is who they say, but has no role in this app."""

    kind = "no_role"

    def __init__(self, reason: str = "no role in this app", *, kind: str | None = None) -> None:
        super().__init__(reason, kind=kind)


class Unavailable(SignInFailed):
    """The auth service gave no answer about this person: it was unreachable, or failed.

    Not a refusal. A session may be kept and the request answered 503, but nothing that needs
    a fresh answer may go ahead. An app that only knows :class:`SignInFailed` still fails closed.
    """


#: What to tell the person for each ``kind``, with ``{app}`` for the app's name. Plain words,
#: one way out each. Apps may reword them, but should keep one message and one action.
MESSAGES: dict[str, dict[str, str]] = {
    "failed": {
        "title": "That sign-in didn't go through.",
        "body": "Nothing was changed. Please try again.",
        "action": "Try again",
    },
    "expired": {
        "title": "That sign-in took too long.",
        "body": "For your safety it expired. Please sign in again.",
        "action": "Sign in again",
    },
    "no_role": {
        "title": "This Google account doesn't have access to {app} yet.",
        "body": "If you use more than one Google account, try another one. "
        "Otherwise, ask the owner to add you.",
        "action": "Use a different Google account",
    },
    "removed": {
        "title": "Your access to {app} has ended.",
        "body": "You've been signed out. If you think this is a mistake, ask the owner.",
        "action": "OK",
    },
}
