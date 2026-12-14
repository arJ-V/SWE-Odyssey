"""Where the APIs are.

A customer is given the base URL of each API's stage: UploadAPI (uploads, the asset list),
DeliveryAPI (download links), PortalAPI (the library, usage, shares, analysis, webhooks) and, for
partners who hold a share token, ShareAPI. `Endpoints` holds them.

Inside a development environment the stages sit behind the AWS endpoint
(`$AWS_ENDPOINT_URL/restapis/<api id>/<stage>/_user_request_`); `discover()` looks the APIs up by name
there, as tools/_client.py does. It needs boto3, which the SDK otherwise does not.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

API_NAMES = {"upload": "UploadAPI", "delivery": "DeliveryAPI", "portal": "PortalAPI", "shares": "ShareAPI"}
STAGE = "prod"


@dataclass(frozen=True)
class Endpoints:
    upload: str
    delivery: str
    portal: str
    shares: str | None = None

    def base(self, api: str) -> str:
        found = getattr(self, api, None)
        if not found:
            raise ValueError(f"no {API_NAMES.get(api, api)} endpoint was given")
        return found


def stage_url(endpoint: str, api_id: str, stage: str = STAGE) -> str:
    return f"{endpoint.rstrip('/')}/restapis/{api_id}/{stage}/_user_request_"


def discover(endpoint: str | None = None, *, stage: str = STAGE, client=None) -> Endpoints:
    """The stage URLs of the deployed APIs, found by name. `client` is an API Gateway client (default:
    boto3's, for `endpoint` or AWS_ENDPOINT_URL)."""
    endpoint = endpoint or os.environ.get("AWS_ENDPOINT_URL") or "http://localhost:4566"
    if client is None:
        import boto3
        client = boto3.client("apigateway", endpoint_url=endpoint,
                              region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
    found: dict[str, str] = {}
    position = None
    while True:
        page = client.get_rest_apis(limit=500, **({"position": position} if position else {}))
        for api in page.get("items", []):
            found.setdefault(api["name"], api["id"])
        position = page.get("position")
        if not position:
            break
    missing = [name for key, name in API_NAMES.items() if key != "shares" and name not in found]
    if missing:
        raise LookupError(f"not deployed at {endpoint}: {', '.join(missing)}")
    urls = {key: stage_url(endpoint, found[name], stage) for key, name in API_NAMES.items() if name in found}
    return Endpoints(**urls)
