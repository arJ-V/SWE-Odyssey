"""One HTTP POST to a tenant's endpoint, and what came of it.

The host is resolved for every attempt and refused when it resolves to a loopback, link-local
(instance metadata), multicast, unspecified or reserved address; private networks are allowed. A 3xx
is a failed answer and is not followed (it would carry a signed body to a host nobody registered).
TIMEOUT_SEC bounds the attempt. Kept: the status, the time taken and the start of the answer's body
(KEEP_CHARS), never the request's headers.
"""

from __future__ import annotations

import ipaddress
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

TIMEOUT_SEC = 5
KEEP_CHARS = 256
USER_AGENT = "mediavault-webhooks/1"


@dataclass
class Outcome:
    status: int | None             # the HTTP status, when the endpoint answered
    error: str | None              # why there was no usable answer, when there was none
    duration_ms: int
    response: str = ""

    @property
    def delivered(self) -> bool:
        return self.status is not None and 200 <= self.status < 300

    def record(self) -> dict:
        found = {"duration_ms": self.duration_ms, "outcome": "delivered" if self.delivered else "failed"}
        if self.status is not None:
            found["http_status"] = self.status
        if self.error:
            found["error"] = self.error
        if self.response:
            found["response"] = self.response
        return found


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib's signature
        return None


_opener = urllib.request.build_opener(_NoRedirects, urllib.request.ProxyHandler({}))


def refused_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    return ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved


def resolve(host: str, port: int) -> list[str]:
    return sorted({info[4][0] for info in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)})


def _clip(raw: bytes) -> str:
    return raw[:KEEP_CHARS * 4].decode("utf-8", "replace")[:KEEP_CHARS]


def post(url: str, body: bytes, headers: dict[str, str], *, timeout: float = TIMEOUT_SEC,
         resolver=resolve, opener=None) -> Outcome:
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    parts = urlsplit(url)
    try:
        addresses = resolver(parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80))
    except (OSError, UnicodeError) as exc:
        return Outcome(None, f"dns: {type(exc).__name__}", took())
    if not addresses:
        return Outcome(None, "dns: no address", took())
    if any(refused_address(a) for a in addresses):
        return Outcome(None, "address_not_allowed", took())
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers=dict(headers, **{"Content-Type": "application/json",
                                                              "User-Agent": USER_AGENT}))
    try:
        with (opener or _opener).open(request, timeout=timeout) as answer:
            return Outcome(answer.status, None, took(), _clip(answer.read(KEEP_CHARS * 4)))
    except urllib.error.HTTPError as exc:
        try:
            text = _clip(exc.read(KEEP_CHARS * 4))
        except OSError:
            text = ""
        return Outcome(exc.code, None, took(), text)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        name = "timeout" if isinstance(reason, (socket.timeout, TimeoutError)) else type(reason).__name__
        return Outcome(None, f"connection: {name}", took())
