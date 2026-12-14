"""HTTP for the SDK: one session, the tenant header, JSON in and out, and retries where a retry is safe.

A request is retried when the service could not take it (429, 502, 503, 504, or no connection) and the
request does not change anything (GET), or changes it in a way that cannot happen twice. POSTs that
create something (an upload, a share) are sent once: retrying one after a lost answer could make two.
"""

from __future__ import annotations

import random
import time

import requests

from mediavault import errors

USER_AGENT = "mediavault-python/1"
TENANT_HEADER = "X-Tenant-Id"
TIMEOUT = 60
ATTEMPTS = 4
FIRST_WAIT = 0.5
LONGEST_WAIT = 8.0


class Transport:
    def __init__(self, tenant: str, *, session: requests.Session | None = None, timeout: float = TIMEOUT,
                 attempts: int = ATTEMPTS, sleep=time.sleep):
        if not tenant:
            raise ValueError("a tenant id is required")
        self.tenant = tenant
        self.session = session or requests.Session()
        self.timeout, self.attempts, self.sleep = timeout, max(1, attempts), sleep

    def _wait(self, attempt: int) -> float:
        base = min(LONGEST_WAIT, FIRST_WAIT * 2 ** attempt)
        return base / 2 + random.uniform(0, base / 2)

    def call(self, method: str, base: str, path: str, *, body: dict | None = None, query: dict | None = None,
             retry: bool | None = None, expect: tuple[int, ...] = ()) -> tuple[int, dict, dict]:
        """(status, JSON body, headers). Statuses below 300, and those in `expect`, are answers; any
        other raises ApiError. `retry` defaults to True for GET and DELETE, False otherwise."""
        method = method.upper()
        retry = method in ("GET", "DELETE") if retry is None else retry
        url = base.rstrip("/") + "/" + path.lstrip("/")
        headers = {TENANT_HEADER: self.tenant, "User-Agent": USER_AGENT, "Accept": "application/json"}
        params = {k: v for k, v in (query or {}).items() if v is not None}
        for attempt in range(self.attempts if retry else 1):
            last = attempt == (self.attempts if retry else 1) - 1
            try:
                response = self.session.request(method, url, json=body, params=params or None, headers=headers,
                                                timeout=self.timeout, allow_redirects=False)
            except requests.ConnectionError:
                if last:
                    raise
                self.sleep(self._wait(attempt))
                continue
            if response.status_code in (429, 502, 503, 504) and not last:
                self.sleep(self._wait(attempt))
                continue
            return self._answer(method, path, response, expect)
        raise AssertionError("unreachable")

    @staticmethod
    def _answer(method: str, path: str, response, expect: tuple[int, ...]) -> tuple[int, dict, dict]:
        try:
            payload = response.json() if response.content else {}
        except ValueError:
            payload = {"error": "not_json", "message": response.text[:300]}
        if response.status_code < 300 or response.status_code in expect:
            return response.status_code, payload if isinstance(payload, dict) else {"value": payload}, dict(response.headers)
        payload = payload if isinstance(payload, dict) else {}
        code = payload.get("error") or ("forbidden" if response.status_code == 403 else "http_error")
        raise errors.ApiError(response.status_code, code, payload.get("message") or "", method=method, path=path,
                              request_id=response.headers.get("X-Request-Id"))

    def put_bytes(self, url: str, data: bytes, headers: dict) -> None:
        """PUT to a presigned link with exactly the headers the API handed out."""
        response = self.session.put(url, data=data, headers=headers, timeout=max(self.timeout, 300))
        if response.status_code >= 300:
            raise errors.TransferError("upload", response.status_code, response.text[:300])

    def get_bytes(self, url: str) -> bytes:
        """GET a presigned link: a plain GET, no tenant header, no credentials."""
        for attempt in range(self.attempts):
            response = requests.get(url, timeout=max(self.timeout, 300))
            if response.status_code < 300:
                return response.content
            if response.status_code not in (500, 502, 503, 504) or attempt == self.attempts - 1:
                raise errors.TransferError("download", response.status_code, response.text[:300])
            self.sleep(self._wait(attempt))
        raise AssertionError("unreachable")
