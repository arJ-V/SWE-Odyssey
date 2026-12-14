"""The gateway's child endpoint, ``POST /v1/tokens/child`` (ADR 0002, "Children").

The parent token is the bearer; the body is the caveat as a full request (caveat.py); the answer
is ``{"token": "..."}``. Errors come back in the house shape (ADR 0006),
``{"error": {"code", "message", "correlation_id"}}``, and are raised as :class:`GatewayError`
with that code. The child is returned exactly as the gateway minted it.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Mapping, Optional, Union

from .caveat import Caveat
from .errors import GatewayError
from .token import inspect

DEFAULT_GATEWAY = "http://127.0.0.1:8080"
"""A workstation's gateway (`bin/gatectl up`). Partners set ``GK_GATEWAY`` or pass ``gateway``."""

CHILD_PATH = "/v1/tokens/child"

USER_AGENT = "gktoken-python/0.3.0"


class Client:
    """A gateway, by its base URL. ``timeout`` is in seconds, per request."""

    def __init__(self, gateway: Optional[str] = None, timeout: float = 10.0):
        self.gateway = (gateway or os.environ.get("GK_GATEWAY") or DEFAULT_GATEWAY).rstrip("/")
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"Client({self.gateway!r})"

    def attenuate(self, token: str, caveat: Union[Caveat, Mapping[str, Any]]) -> str:
        """A child of ``token`` narrowed by ``caveat``, minted by the gateway."""
        parent = inspect(token)
        body = Caveat.of(caveat).to_request(parent)
        answer = self._post(CHILD_PATH, token.strip(), body)
        child = answer.get("token")
        if not isinstance(child, str) or not child:
            raise GatewayError("bad_response", "the gateway's answer has no token", status=200)
        return child

    def _post(self, path: str, bearer: str, body: Mapping[str, Any]) -> Mapping[str, Any]:
        request = urllib.request.Request(
            self.gateway + path,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {bearer}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as e:
            raise _refusal(e.code, e.read()) from None
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise GatewayError("gateway_unreachable", f"{self.gateway}: {reason}") from None
        try:
            answer = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GatewayError("bad_response", "the gateway's answer is not JSON", status=status) from None
        if not isinstance(answer, dict):
            raise GatewayError("bad_response", "the gateway's answer is not a JSON object", status=status)
        return answer


def _refusal(status: int, raw: bytes) -> GatewayError:
    """A house error body as a GatewayError; anything else (a proxy's page) as ``bad_response``."""
    try:
        error = json.loads(raw.decode("utf-8")).get("error")
        code, message = error["code"], error.get("message", "")
        if not isinstance(code, str):
            raise TypeError
    except (UnicodeDecodeError, ValueError, AttributeError, KeyError, TypeError):
        return GatewayError("bad_response", f"HTTP {status} without a gatekeep error", status=status)
    correlation = error.get("correlation_id")
    return GatewayError(code, str(message), status=status, correlation_id=correlation if isinstance(correlation, str) else None)


_default: Optional[Client] = None


def default_client() -> Client:
    """The client :func:`attenuate` uses: ``GK_GATEWAY``, else the workstation's gateway."""
    global _default
    if _default is None or _default.gateway != (os.environ.get("GK_GATEWAY") or DEFAULT_GATEWAY).rstrip("/"):
        _default = Client()
    return _default


def attenuate(token: str, caveat: Union[Caveat, Mapping[str, Any]], *, client: Optional[Client] = None) -> str:
    """A child of ``token`` narrowed by ``caveat`` (a :class:`Caveat` or a mapping with any of
    ``scopes``, ``expires_in``, ``prefix``, ``label``)."""
    return (client or default_client()).attenuate(token, caveat)
