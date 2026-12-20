"""Instrument a Starlette/FastAPI application using its own fixed route map."""

import time

from observationkit.capture import recorder


def instrument(app, app_id, routes):
    record = recorder(app_id, routes)
    if not record:
        return

    def middleware(app):
        async def observe(scope, receive, send):
            if scope["type"] != "http" or (scope["method"], scope["path"]) not in routes:
                return await app(scope, receive, send)
            started = time.monotonic()
            status = 500

            async def forward(message):
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                await send(message)

            try:
                await app(scope, receive, forward)
            finally:
                record(scope["method"], scope["path"], status, started)

        return observe

    app.add_middleware(middleware)
