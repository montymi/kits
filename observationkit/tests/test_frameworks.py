"""Installed-package HTTP integration for all three consuming frameworks."""

from functools import partial
from queue import Queue

import httpx
import pytest

from observationkit.asgi import instrument as asgi_instrument
from observationkit.django import middleware as django_middleware
from observationkit.flask import instrument as flask_instrument

ROUTES = {("POST", "/language/run"): "language_run"}


@pytest.fixture
def received(monkeypatch):
    for key, value in {
        "POSTHOG_ENABLED": "true",
        "POSTHOG_ENVIRONMENT": "production",
        "RAILWAY_ENVIRONMENT_NAME": "production",
        "POSTHOG_PROJECT_TOKEN": "phc_testonly0000000",
        "APP_RELEASE": "unknown",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
    received = Queue()

    def intercepted(url, **kw):
        received.put(kw["json"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", intercepted)
    return received


# Django imports this callable exactly as a consuming app's small configuration module.
middleware = partial(django_middleware, app_id="test", routes=ROUTES)


def django_view(request):
    from django.http import HttpResponse

    return HttpResponse("ok", status=202)


@pytest.mark.parametrize("framework", ["asgi", "django", "flask"])
def test_framework_http_contract(framework, received):
    if framework == "asgi":
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        asgi_instrument(app, "test", ROUTES)
        app.post("/language/run", status_code=202)(lambda: {"ok": True})
        client = TestClient(app)
        send = lambda method, path: client.request(  # noqa: E731
            method,
            path,
            params={"q": "private"},
            json={"q": "private"},
            headers={"Authorization": "private"},
        )
    elif framework == "flask":
        from flask import Flask

        app = Flask(__name__)
        flask_instrument(app, "test", ROUTES)
        app.add_url_rule("/language/run", "run", lambda: ("ok", 202), methods=["POST"])
        send = lambda method, path: app.test_client().open(  # noqa: E731
            path,
            method=method,
            json={"q": "private"},
            headers={"Authorization": "private"},
        )
    else:
        import django
        from django.conf import settings
        from django.test import Client
        from django.urls import path

        if not settings.configured:
            settings.configure(
                SECRET_KEY="synthetic-test-key",
                ROOT_URLCONF=__name__,
                ALLOWED_HOSTS=["testserver"],
                MIDDLEWARE=[__name__ + ".middleware"],
            )
            django.setup()
        global urlpatterns
        urlpatterns = [path("language/run", django_view)]
        client = Client()
        send = lambda method, path: getattr(client, method.lower())(  # noqa: E731
            path,
            data={"q": "private"},
            HTTP_AUTHORIZATION="private",
        )
    send("GET", "/unrelated")
    assert send("POST", "/language/run").status_code == 202
    item = received.get(timeout=2)
    assert received.empty()
    assert item["properties"]["operation"] == "language_run"
    assert item["properties"]["http_class"] == "2xx"
    assert item["properties"]["release"] == "unknown"
    assert "private" not in str(item)
