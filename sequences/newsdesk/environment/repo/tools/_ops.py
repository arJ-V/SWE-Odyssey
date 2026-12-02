"""What every operator tool needs: invoking a service's admin operation and calling ContentAPI.

Tools never write to tables, queues or the site bucket themselves; they ask the owning service.
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import boto3  # noqa: E402
import requests  # noqa: E402
from botocore.config import Config  # noqa: E402

from common import aws, config  # noqa: E402

_invoker = []


def _lambda():
    # Operator invocations can run long (bulk loads, repairs). Wait for them, and never send one
    # twice: a retried invoke would run the operation a second time beside the first.
    if not _invoker:
        _invoker.append(boto3.client("lambda", endpoint_url=aws.client("lambda").meta.endpoint_url, config=Config(
            region_name=config.REGION, read_timeout=300, connect_timeout=10, retries={"max_attempts": 1})))
    return _invoker[0]


def invoke(function, payload, attempts=3):
    """Invoke a function synchronously and return its decoded result; raise if it failed.

    An invocation that ran into the function's timeout is tried again (the operations tools call
    are safe to repeat); any other failure is raised at once.
    """
    for attempt in range(attempts):
        response = _lambda().invoke(FunctionName=function, Payload=json.dumps(payload).encode())
        body = response["Payload"].read().decode() or "null"
        if not response.get("FunctionError"):
            return json.loads(body)
        if "Task timed out" not in body or attempt == attempts - 1:
            raise RuntimeError(f"{function} failed: {body[:2000]}")


def admin(function, operation, **arguments):
    return invoke(function, {"admin": operation, **arguments})


def api_url(path):
    apis = [a for a in aws.client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == config.API_NAME]
    if not apis:
        raise RuntimeError(f"{config.API_NAME} is not deployed")
    endpoint = aws.client("apigateway").meta.endpoint_url
    return f"{endpoint}/restapis/{apis[0]['id']}/{config.API_STAGE}/_user_request_/{path.lstrip('/')}"


def api(method, path, body=None):
    """Call ContentAPI; returns (status, decoded body)."""
    response = requests.request(method, api_url(path), json=body, timeout=60)
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text
