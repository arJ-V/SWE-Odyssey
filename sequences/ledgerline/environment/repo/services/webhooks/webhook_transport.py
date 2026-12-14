"""Calling an endpoint: one POST, no redirects, a hard timeout, and what happened, as data.

An attempt succeeds when the endpoint answers 2xx within the contract's `timeout_seconds`. Anything
else is a failure the delivery records: the status (3xx included: a redirect is not followed,
because the signature covers a body meant for the URL the merchant registered), or the error when
there was no answer (`timeout`, `connection`, `tls`, `dns`). At most 300 characters of the
endpoint's answer are kept, to help support read what the merchant's server said.
"""

from __future__ import annotations

import socket
import ssl
import time
import urllib.error
import urllib.request

KEEP = 300


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _opener():
    return _OPENER


def classify(exc: BaseException) -> str:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason):
        return "timeout"
    if isinstance(reason, ssl.SSLError):
        return "tls"
    if isinstance(reason, socket.gaierror):
        return "dns"
    return "connection"


def post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> dict:
    """{"ok", "status" (None without an answer), "error", "answer", "ms"}"""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    started = time.monotonic()
    status, error, answer = None, None, ""
    try:
        with _opener().open(request, timeout=timeout) as response:
            status = response.status
            answer = response.read(KEEP).decode(errors="replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            answer = exc.read(KEEP).decode(errors="replace")
        except Exception:      # the answer is only kept to help; reading it may fail too
            answer = ""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        error = classify(exc) if not isinstance(exc, ValueError) else "invalid_url"
        answer = str(getattr(exc, "reason", exc))[:KEEP]
    elapsed = int((time.monotonic() - started) * 1000)
    ok = status is not None and 200 <= status < 300
    return {"ok": ok, "status": status, "error": error if not ok and status is None else (None if ok else "status"),
            "answer": answer[:KEEP], "ms": elapsed}
