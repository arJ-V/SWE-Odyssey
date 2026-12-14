"""Calling the AdminAPI from the workstation: where its stage is, who the operator is, and what an
error looks like to the person at the terminal."""

from __future__ import annotations

import getpass
import json
import os
import re
import socket
import sys
from urllib.parse import quote, urlencode

import requests

API = "AdminAPI"
OPERATOR_ENV = "MV_OPERATOR"
TIMEOUT = 60


class ConsoleError(Exception):
    """The AdminAPI refused a request, or could not be reached."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.status, self.code, self.message = status, code, message


def operator() -> str:
    """The operator's name for the audit trail: MV_OPERATOR, or <user>@<host>."""
    name = os.environ.get(OPERATOR_ENV) or f"{getpass.getuser()}@{socket.gethostname().split('.')[0]}"
    return re.sub(r"[^A-Za-z0-9._@+-]", "-", name)[:96]


def path(*parts: str) -> str:
    """A route path with each part escaped, e.g. path("tenants", tid, "contract")."""
    return "/" + "/".join(quote(str(part), safe="") for part in parts)


class Client:
    """A small client for one AdminAPI stage. `transport` replaces HTTP in tests: it is called as
    transport(method, path, body, params, headers) and returns (status, decoded body)."""

    def __init__(self, base_url: str | None = None, transport=None, who: str | None = None):
        self._base_url, self._transport, self.operator = base_url, transport, who or operator()

    def base_url(self) -> str:
        if self._base_url is None:
            from common import aws, config
            apis = [a for a in aws.client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == API]
            if not apis:
                raise ConsoleError(0, "not_deployed", f"REST API {API} is not deployed "
                                                      "(python3 deploy/deploy.py --component admin_api)")
            self._base_url = f"{config.ENDPOINT}/restapis/{apis[0]['id']}/{config.API_STAGE}/_user_request_"
        return self._base_url

    def request(self, method: str, route: str, body: dict | None = None, params: dict | None = None) -> dict:
        headers = {"X-Operator": self.operator}
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if self._transport is not None:
            status, answer = self._transport(method, route, body, params, headers)
        else:
            url = self.base_url() + route + (f"?{urlencode(params)}" if params else "")
            try:
                response = requests.request(method, url, json=body, headers=headers, timeout=TIMEOUT)
            except requests.RequestException as exc:
                raise ConsoleError(0, "unreachable", str(exc)) from exc
            status = response.status_code
            try:
                answer = response.json()
            except ValueError:
                answer = {"error": "bad_answer", "message": response.text[:500]}
        if status >= 300:
            raise ConsoleError(status, answer.get("error") or answer.get("message") or "error",
                               answer.get("message") or json.dumps(answer)[:500])
        return answer

    def get(self, route: str, **params) -> dict:
        return self.request("GET", route, params=params)

    def put(self, route: str, body: dict) -> dict:
        return self.request("PUT", route, body)

    def post(self, route: str, body: dict) -> dict:
        return self.request("POST", route, body)

    def delete(self, route: str, body: dict) -> dict:
        return self.request("DELETE", route, body)


def run(command: str, action, *args) -> int:
    """Run one command and turn an AdminAPI refusal into a message and exit status 1."""
    try:
        return action(*args) or 0
    except ConsoleError as exc:
        status = f" ({exc.status})" if exc.status else ""
        print(f"mvctl {command}: {exc.code}{status}: {exc.message}", file=sys.stderr)
        return 1
