"""API Gateway (Lambda proxy) request and response helpers."""

import json


class ApiError(Exception):
    def __init__(self, status, code, **details):
        super().__init__(code)
        self.status, self.code, self.details = status, code, details


def response(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, sort_keys=True)}


def error(exc):
    return response(exc.status, {"error": exc.code, **exc.details})


def json_body(event):
    raw = event.get("body")
    if raw in (None, ""):
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        raise ApiError(400, "invalid_json")
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_json")
    return body


def path_param(event, name):
    return (event.get("pathParameters") or {}).get(name)


def query_param(event, name, default=None):
    return (event.get("queryStringParameters") or {}).get(name, default)
