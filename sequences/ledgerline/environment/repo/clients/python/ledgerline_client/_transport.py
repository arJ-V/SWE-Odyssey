"""HTTP for the clients: JSON in and out, retries that keep the request as it was.

A lost answer, 429 or 5xx is retried with the same method, path and body, so a retried POST is the
same request to the ledger (`client_ref`, docs/adr/0003-idempotency.md). Waits double from
`backoff`; a longer `Retry-After` is honoured up to `max_wait`.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

RETRYABLE_STATUS = (429, 500, 502, 503, 504)
LOST = (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)


class ApiError(RuntimeError):
    """The API answered with an error. `status` is the HTTP status, `body` the parsed answer and
    `code` its `error` field (`invalid_request`, `refund_exceeds_capture`, ...)."""

    def __init__(self, status: int, body: dict):
        super().__init__(f"LedgerAPI answered {status}: {body}")
        self.status, self.body = status, body

    @property
    def code(self) -> str:
        return str(self.body.get("error", "")) if isinstance(self.body, dict) else ""

    @property
    def retryable(self) -> bool:
        return self.status in RETRYABLE_STATUS


def parse_json(raw: bytes) -> dict:
    try:
        return json.loads(raw.decode() or "{}")
    except ValueError:
        return {"raw": raw.decode(errors="replace")}


def retry_after(exc: urllib.error.HTTPError) -> float | None:
    headers = getattr(exc, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


class Transport:
    def __init__(self, base_url: str, headers: dict[str, str], *, timeout: float, retries: int, backoff: float,
                 max_wait: float = 30.0, opener=None, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.headers = dict(headers)
        self.timeout, self.retries, self.backoff, self.max_wait = timeout, retries, backoff, max_wait
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self.attempts = 0

    def url(self, path: str, query: dict | None = None) -> str:
        url = f"{self.base_url}/{path.lstrip('/')}"
        pairs = [(key, str(value)) for key, value in (query or {}).items() if value not in (None, "")]
        return f"{url}?{urllib.parse.urlencode(pairs)}" if pairs else url

    def wait(self, attempt: int, hinted: float | None) -> None:
        delay = self.backoff * (2 ** (attempt - 1))
        if hinted is not None and hinted > delay:
            delay = hinted
        self._sleep(min(delay, self.max_wait))

    def request(self, method: str, path: str, body: dict | None = None, query: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        url = self.url(path, query)
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
        last: Exception | None = None
        hinted: float | None = None
        for attempt in range(self.retries + 1):
            if attempt:
                self.wait(attempt, hinted)
            hinted = None
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            self.attempts += 1
            try:
                with self._open(request, timeout=self.timeout) as answer:
                    return parse_json(answer.read())
            except urllib.error.HTTPError as exc:
                payload = parse_json(exc.read())
                if exc.code not in RETRYABLE_STATUS:
                    raise ApiError(exc.code, payload) from None
                last, hinted = ApiError(exc.code, payload), retry_after(exc)
            except LOST as exc:
                last = exc
        raise last  # type: ignore[misc]
