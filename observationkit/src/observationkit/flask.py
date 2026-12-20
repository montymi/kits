"""Instrument a Flask application using its own fixed route map."""

import time

from observationkit.capture import recorder


def instrument(app, app_id, routes):
    record = recorder(app_id, routes)
    if not record:
        return
    from flask import g, request

    @app.before_request
    def start_timer():
        g.observation_start = time.monotonic()

    @app.after_request
    def observe(response):
        if hasattr(g, "observation_start"):
            record(request.method, request.path, response.status_code, g.observation_start)
        return response
