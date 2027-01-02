"""What kits an app runs: the document Hades reads at ``/.well-known/montymi/kits.json``.

Hades checks every app's running kits against the network's floor once a day (the contract is
``docs/contracts/kits.md`` in Charon). An app serves the versions it *runs*, read from what is
installed, never written by hand::

    from authkit.kits import router
    app.include_router(router)      # GET /.well-known/montymi/kits.json, public

The document names each installed ``montymi-<kit>`` package by ``<kit>``. Mount the route with
no sign-in (Hades fetches it anonymously); list ``/.well-known/montymi/kits.json`` among the
public paths in the app's ``unguarded_routes`` test.
"""

from __future__ import annotations

from importlib.metadata import distributions

PREFIX = "montymi-"
PATH = "/.well-known/montymi/kits.json"


def installed() -> dict[str, str]:
    """``{"authkit": "0.3.1", ...}``: every installed ``montymi-*`` package, by kit name."""
    found: dict[str, str] = {}
    for dist in distributions():
        name = (dist.metadata["Name"] or "").lower().replace("_", "-")
        if name.startswith(PREFIX) and len(name) > len(PREFIX):
            found[name[len(PREFIX) :]] = dist.version
    return dict(sorted(found.items()))


def document(*, runtime=None) -> dict[str, object]:
    """The body of kits.json (format 1)."""
    result: dict[str, object] = {"montymi": 1, "kits": installed()}
    if runtime is not None:
        from authkit.evidence import RuntimeReport

        if not isinstance(runtime, RuntimeReport):
            raise ValueError("expected a non-secret RuntimeReport")
        result["runtime"] = runtime.document()
    return result


def _router():
    from fastapi import APIRouter

    router = APIRouter()

    @router.get(PATH, include_in_schema=False)
    def kits() -> dict[str, object]:
        return document()

    return router


def __getattr__(name: str):
    # `router` needs fastapi (the extra); `installed` and `document` do not.
    if name == "router":
        return _router()
    raise AttributeError(name)
