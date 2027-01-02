"""The reference app, run as a real server beside a real (fake) auth service, and driven over HTTP.

Nothing here knows how the kits were installed (from source, from built wheels, from a release URL):
that is the point. `scripts/template.sh` installs them one way or another, then runs these.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from fake_idp import CLIENT_ID, GATEWAY_CLIENT, PROJECT, FakeIdp

sys.path.insert(0, str(Path(__file__).resolve().parent))


# The built frontend (npm run build in template/app/frontend). scripts/template.sh builds it
# against the kits as installed; the page tests below fail, not skip, when it is not there.
FRONTEND = Path(__file__).resolve().parents[1] / "app" / "frontend"
FRONTEND_DIST = Path(os.environ.get("TEMPLATE_FRONTEND_DIST") or FRONTEND / "dist")


@pytest.fixture(scope="session")
def built_frontend() -> Path:
    assert FRONTEND_DIST.is_dir(), (
        f"{FRONTEND_DIST} is missing: build the frontend first (scripts/template.sh does)"
    )
    return FRONTEND_DIST


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def idp():
    server = FakeIdp().start()
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def _fresh_idp(idp):
    idp.subject, idp.roles = "user-1", {"player": {"org-1": "players.auth.test"}}
    # One session id per test: a logout notice naming a session ends every session with that id.
    idp.session_id, idp.deny = f"session-{uuid.uuid4().hex[:8]}", False
    idp.requests.clear()


@pytest.fixture(scope="session")
def app_url(idp, tmp_path_factory):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "PUBLIC_URL": url,
        "APP_DEVELOPMENT": "1",
        "AUTH_ORG_ID": "org-players",
        "AUTH_ISSUER": idp.issuer,
        "AUTH_CLIENT_ID": CLIENT_ID,
        "AUTH_PROJECT_ID": PROJECT,
        "AUTH_STATE_SECRET": "ab" * 32,
        "GATEWAY_CLIENTS": GATEWAY_CLIENT,
        "APP_DB": str(tmp_path_factory.mktemp("db") / "app.db"),
        "APP_INSECURE_COOKIES": "1",  # the test speaks http
    }
    if FRONTEND_DIST.is_dir():
        env["APP_FRONTEND_DIST"] = str(FRONTEND_DIST)
    env.pop("APP_DEV_USER", None)
    log = (
        Path(__file__).resolve().parent / ".app.log"
    )  # kept for reading after a failure
    image = os.environ.get("TEMPLATE_DOCKER_IMAGE")
    name = f"reference-app-{port}"
    if image:
        # The app as the image ships it, on the host's network so the fake auth service is reachable.
        flags = [
            f"-e{key}={env[key]}"
            for key in (
                "PUBLIC_URL",
                "APP_DEVELOPMENT",
                "AUTH_ORG_ID",
                "AUTH_ISSUER",
                "AUTH_CLIENT_ID",
                "AUTH_PROJECT_ID",
                "AUTH_STATE_SECRET",
                "GATEWAY_CLIENTS",
                "APP_INSECURE_COOKIES",
            )
        ]
        command = [
            "docker",
            "run",
            "--rm",
            "--network",
            "host",
            "--name",
            name,
            *flags,
            image,
        ]
        command += [
            "uvicorn",
            "reference_app.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ]
    else:
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "reference_app.app:app",
            "--port",
            str(port),
        ]
    with open(log, "wb") as out:
        # A test fixture that starts the reference app from an argument list, with no shell.
        # nosemgrep: opengrep-rules.python.lang.security.audit.dangerous-subprocess-use-audit, opengrep-rules.python.lang.security.audit.dangerous-subprocess-use-tainted-env-args
        proc = subprocess.Popen(command, env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 30
            while time.time() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"the app exited:\n{log.read_text()}")
                try:
                    if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.2)
            else:
                raise RuntimeError(
                    f"the app never answered /health:\n{log.read_text()}"
                )
            yield url
        finally:
            if image:
                subprocess.run(
                    ["docker", "rm", "-f", name], capture_output=True, check=False
                )
            proc.terminate()
            proc.wait(timeout=10)


@pytest.fixture
def browser(app_url):
    """A browser: its own cookie jar, and redirects followed by hand so each hop can be seen."""
    with httpx.Client(base_url=app_url, follow_redirects=False, timeout=10) as client:
        yield client


def sign_in(
    browser: httpx.Client, idp: FakeIdp, return_to: str = "/library"
) -> httpx.Response:
    """The whole trip: the app's /start, the auth service's authorize, the app's /callback."""
    start = browser.get("/api/auth/start", params={"return_to": return_to})
    assert start.status_code == 303, start.text
    authorize = httpx.get(start.headers["location"], follow_redirects=False, timeout=10)
    assert authorize.status_code == 302, authorize.text
    parts = urlsplit(authorize.headers["location"])
    done = browser.get(f"{parts.path}?{parts.query}")
    browser.headers["Origin"] = str(browser.base_url).rstrip("/")
    return done
