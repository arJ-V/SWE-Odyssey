"""A stand-in for urllib.request.urlopen: scripted answers, every request kept (clients/python tests).

    api = FakeApi([200, {"status": "accepted"}], "timeout", [503, {}, {"Retry-After": "2"}])
    client = Client("https://api.example", "mer-example", opener=api.open, sleep=api.sleep)

An answer is (status, body[, headers]) or "timeout" / "reset" for an answer that is lost. The last
answer repeats when the script runs out.
"""

from __future__ import annotations

import io
import json
import socket
import sys
import urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "clients" / "python") not in sys.path:
    sys.path.insert(0, str(REPO / "clients" / "python"))


class _Answer(io.BytesIO):
    def __init__(self, status: int, body: bytes):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _Headers(dict):
    def get(self, key, default=None):
        for name, value in self.items():
            if name.lower() == key.lower():
                return value
        return default


class FakeApi:
    def __init__(self, *answers):
        self.answers = list(answers) or [(200, {})]
        self.requests: list[dict] = []
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)

    def open(self, request, timeout):
        body = request.data
        self.requests.append({"method": request.get_method(), "url": request.full_url, "timeout": timeout,
                              "headers": {k.lower(): v for k, v in request.header_items()},
                              "body": json.loads(body) if body else None, "raw": body})
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if answer == "timeout":
            raise socket.timeout("timed out")
        if answer == "reset":
            raise ConnectionResetError("connection reset by peer")
        status, payload = answer[0], answer[1]
        headers = _Headers(answer[2] if len(answer) > 2 else {})
        data = json.dumps(payload).encode()
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "error", headers, io.BytesIO(data))
        return _Answer(status, data)
