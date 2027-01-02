"""Django middleware configured with the application's fixed route map."""

import time

from observationkit.capture import recorder


def middleware(get_response, *, app_id, routes):
    record = recorder(app_id, routes)
    if not record:
        return get_response

    def observe(request):
        started = time.monotonic()
        response = get_response(request)
        record(request.method, request.path_info, response.status_code, started)
        return response

    return observe
