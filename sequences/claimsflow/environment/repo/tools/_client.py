"""What the operator scripts share: the repository on the path, AWS clients, the API's address,
function invocation and form uploads."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import boto3  # noqa: E402
import requests  # noqa: E402

from common import config  # noqa: E402


def invoke(function: str, payload: dict) -> dict:
    """Call a function and return its answer; exit with its error if it failed."""
    out = config.client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    body = out["Payload"].read().decode() or "null"
    if out.get("FunctionError"):
        raise SystemExit(f"{function} failed: {body[:1500]}")
    return json.loads(body)


def api_url(path: str) -> str:
    apis = [a for a in config.client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == config.API_NAME]
    if not apis:
        raise SystemExit(f"{config.API_NAME} is not deployed")
    endpoint = config.client("apigateway").meta.endpoint_url
    return f"{endpoint}/restapis/{apis[0]['id']}/{config.API_STAGE}/_user_request_/{path.lstrip('/')}"


def post_form(form: dict, path: Path, filename: str | None = None) -> requests.Response:
    """Upload a file with an upload form ({"url", "fields"}) the API handed out.

    Storage in this environment only takes requests that name a known access key, and a plain
    form post names none, so the post carries the operator's key id in an Authorization header
    (docs/runbooks/documents.md).
    """
    key = boto3.Session().get_credentials().get_frozen_credentials().access_key
    scope = f"{key}/19700101/{config.REGION}/s3/aws4_request"
    headers = {"Authorization": f"AWS4-HMAC-SHA256 Credential={scope}, SignedHeaders=host, Signature=0"}
    with open(path, "rb") as handle:
        return requests.post(form["url"], data=form["fields"], files={"file": (filename or path.name, handle)},
                             headers=headers, timeout=120)


def show(value) -> None:
    from common import db
    print(json.dumps(db.plain(value), indent=1, default=str))
