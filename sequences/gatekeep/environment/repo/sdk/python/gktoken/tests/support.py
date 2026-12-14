"""Shared by the tests: the vectors directory, tokens from it, and a fake gateway."""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VECTORS = Path(os.environ.get("GK_SDK_VECTORS") or Path(__file__).resolve().parents[3] / "vectors")


def vector_tokens() -> Dict[str, Dict[str, Any]]:
    with open(VECTORS / "roots.json", encoding="utf-8") as f:
        return {t["name"]: t for t in json.load(f)["tokens"]}


def token(name: str) -> str:
    return vector_tokens()[name]["token"]


class FakeGateway:
    """A child endpoint that records what it is sent and answers what a test sets:
    ``answer = (status, body bytes)``."""

    def __init__(self) -> None:
        self.requests: List[Tuple[str, str, Dict[str, str], bytes]] = []
        self.answer: Tuple[int, bytes] = (200, b'{"token": "gk1.child.sig"}')
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                fake.requests.append(("POST", self.path, dict(self.headers.items()), self.rfile.read(length)))
                status, body = fake.answer
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeGateway":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    def last_body(self) -> Optional[Dict[str, Any]]:
        return json.loads(self.requests[-1][3]) if self.requests else None


def house_error(code: str, message: str = "", correlation_id: str = "c-1") -> bytes:
    return json.dumps({"error": {"code": code, "message": message, "correlation_id": correlation_id}}).encode()
