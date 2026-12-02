"""nd-content: the editorial API (ContentAPI) and the content service's operator operations.

Invoked two ways:
- by API Gateway (Lambda proxy) for the routes in api/routes.yaml that name nd-content;
- directly with {"admin": "<operation>", ...} by operator tools (tools/, bin/deskctl).
"""

import admin
import routes
from common import http, log


def handler(event, context):
    if "admin" in event:
        return admin.run(event)
    try:
        return routes.dispatch(event)
    except http.ApiError as exc:
        return http.error(exc)
    except Exception as exc:  # noqa: BLE001 - the API answers 500 instead of leaking a stack trace
        log.error("request failed", route=f"{event.get('httpMethod')} {event.get('resource')}", error=repr(exc))
        return http.response(500, {"error": "internal_error"})
