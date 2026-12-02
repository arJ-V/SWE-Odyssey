"""mf-catalog: the public pricing API (Lambda proxy integration behind CatalogAPI).

Routes and request schemas come from operations.py, which `feedctl build-api` generates from
api/openapi.yaml; the functions that serve them are in ops.py.
"""

from runtime import layers

layers.load()

import json  # noqa: E402

from common import log, validation  # noqa: E402

import operations  # noqa: E402
import ops  # noqa: E402


class Request:
    def __init__(self, event: dict, schema: dict | None):
        self.path = event.get("pathParameters") or {}
        self.query = event.get("queryStringParameters") or {}
        self.body = None
        if schema is not None:
            try:
                self.body = json.loads(event.get("body") or "")
            except ValueError:
                raise validation.Invalid("bad_request", "the body is not JSON") from None
            validation.check_schema(schema, self.body)


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def handle(event, context):
    route = operations.ROUTES.get((event.get("httpMethod"), event.get("resource")))
    if route is None:
        return respond(404, {"error": "no_such_route"})
    try:
        request = Request(event, operations.SCHEMAS.get(route["request_model"]) if route["request_model"] else None)
        status, body = getattr(ops, route["handler"])(request)
    except validation.Invalid as exc:
        return respond(400, {"error": exc.reason, "detail": exc.detail})
    log.emit("request", operation=route["operation"], status=status)
    return respond(status, body)
