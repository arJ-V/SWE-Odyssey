"""What the SDK's tests share: the SDK on the import path (from the checkout, as a developer uses it),
and a stand-in for the HTTP session that answers like the APIs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parents[2]
SDK = REPO / "sdk" / "python"
for path in (str(REPO), str(SDK)):
    if path not in sys.path:
        sys.path.insert(0, path)


class Response:
    def __init__(self, status: int, body=None, headers: dict | None = None, content: bytes | None = None):
        self.status_code = status
        self.headers = dict(headers or {})
        self.content = content if content is not None else (json.dumps(body).encode() if body is not None else b"")
        self.text = self.content.decode(errors="replace")

    def json(self):
        return json.loads(self.content)


class Session:
    """Answers requests from a list of (method, path prefix, answer) rules, in order; an answer is a
    Response or a function of the request. Every request is kept in `sent`."""

    def __init__(self):
        self.rules: list[tuple[str, str, object]] = []
        self.sent: list[dict] = []
        self.puts: list[dict] = []

    def on(self, method: str, path: str, answer) -> "Session":
        self.rules.append((method, path, answer))
        return self

    def request(self, method, url, json=None, params=None, headers=None, timeout=None, allow_redirects=True):
        parts = urlsplit(url)
        sent = {"method": method, "url": url, "path": parts.path, "body": json, "params": dict(params or {}),
                "headers": dict(headers or {})}
        self.sent.append(sent)
        for index, (m, prefix, answer) in enumerate(self.rules):
            if m == method and parts.path.endswith(prefix):
                if isinstance(answer, list):
                    found = answer.pop(0)
                    if not answer:
                        self.rules.pop(index)
                    answer = found
                return answer(sent) if callable(answer) else answer
        return Response(404, {"error": "no_route", "message": f"{method} {parts.path}"})

    def put(self, url, data=None, headers=None, timeout=None):
        self.puts.append({"url": url, "data": data, "headers": dict(headers or {})})
        return Response(200, content=b"")


def query(sent: dict) -> dict:
    return {k: v for k, v in sent["params"].items()}


def parsed(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
