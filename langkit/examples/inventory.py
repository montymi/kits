"""A local, credential-free walkthrough for bringing one read API to Styx."""

import argparse
import json
import secrets
import time
from collections.abc import Callable
from typing import Annotated

import jwt
from authkit import AppConfig, Provider
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import StringConstraints

from langkit.fastapi import StyxCaller, StyxRouter

ItemSlug = Annotated[str, StringConstraints(pattern=r"^[a-z]{1,40}$")]


def add_inventory_read(styx: StyxRouter, lookup: Callable[[str, str], int]) -> None:
    """Register an existing lookup function that receives the item and verified subject."""

    @styx.read("stock", examples=["stock apples", "stock pears", "stock oranges"])
    def stock(item: ItemSlug, caller: StyxCaller) -> dict[str, int]:
        """Read stock for an item."""
        return {"in_stock": lookup(item, caller.subject)}


def demo() -> dict:
    # This identity is generated for this process. The demo has no listening port.
    issuer = "https://identity.example.test"
    project = "inventory-project"
    gateway = "demo-gateway"
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class DemoKeys:
        def key_for(self, _token):
            return signing_key.public_key()

    cfg = AppConfig(
        app="inventory",
        provider=Provider(issuer, f"{issuer}/authorize", f"{issuer}/token", f"{issuer}/keys"),
        client_id="demo-inventory",
        client_secret=secrets.token_urlsafe(),
        redirect_uri="https://inventory.example.test/api/auth/callback",
        project_id=project,
        state_secret=secrets.token_bytes(32),
    )
    styx = StyxRouter(
        "inventory",
        auth=cfg,
        gateway_clients=[gateway],
        keys=DemoKeys(),
        name="Inventory",
        describe="Look up stock for an item.",
    )
    calls = []

    def lookup(item: str, subject: str) -> int:
        calls.append((item, subject))
        return {"apples": 12, "pears": 4, "oranges": 7}.get(item, 0)

    add_inventory_read(styx, lookup)
    app = FastAPI()
    app.include_router(styx.router)

    def authorization(audience: str = project, role: bool = True) -> dict[str, str]:
        now = int(time.time())
        claims = {
            "iss": issuer,
            "aud": [audience],
            "sub": "demo-user",
            "client_id": gateway,
            "iat": now,
            "exp": now + 600,
        }
        if role:
            claims[cfg.roles_claim] = {"player": {"org": "players"}}
        token = jwt.encode(claims, signing_key, algorithm="RS256")
        return {"Authorization": f"Bearer {token}"}

    checks = []

    def record(name: str, passed: bool) -> None:
        checks.append({"check": name, "passed": passed})

    with TestClient(app, raise_server_exceptions=False) as client:
        grammar = client.get("/styx/grammar")
        record(
            "Discover a read action",
            grammar.status_code == 200
            and any(
                verb["word"] == "stock" and verb["effect"] == "read"
                for verb in grammar.json()["verbs"]
            ),
        )
        invalid = client.get("/styx/check", params={"q": "stock 12"})
        record(
            "Get a usable suggestion for invalid input",
            invalid.status_code == 200
            and "stock apples" in invalid.json().get("error", {}).get("suggest", []),
        )
        check = client.get("/styx/check", params={"q": "stock apples"})
        record(
            "Check without calling inventory",
            check.status_code == 200
            and check.json().get("canonical") == "stock apples"
            and not calls,
        )
        body = {"q": "stock apples", "expect": "read", "canonical": "stock apples"}
        for name, headers, payload, expected in (
            ("Reject a missing token", {}, body, 401),
            ("Reject a token for another app", authorization("another-project"), body, 401),
            ("Reject a caller without the app role", authorization(role=False), body, 403),
            (
                "Reject a changed request",
                authorization(),
                {**body, "canonical": "stock pears"},
                409,
            ),
        ):
            response = client.post("/styx/run", json=payload, headers=headers)
            record(name, response.status_code == expected and not calls)
        run = client.post("/styx/run", json=body, headers=authorization())
        result = run.json().get("result") if run.status_code == 200 else None
        record(
            "Run as the verified caller",
            result == {"in_stock": 12} and calls == [("apples", "demo-user")],
        )

    return {"ok": all(check["passed"] for check in checks), "checks": checks, "result": result}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print a machine-readable report.")
    args = parser.parse_args()
    report = demo()
    if args.json:
        print(json.dumps(report))
    else:
        for check in report["checks"]:
            label = "PASS" if check["passed"] else "FAIL"
            print(f"{label}  {check['check']}")
        if report["ok"]:
            print("\nTry your own API next. See docs/bring-an-api.md.")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
