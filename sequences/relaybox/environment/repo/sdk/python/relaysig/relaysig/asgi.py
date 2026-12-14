"""An ASGI middleware that refuses requests whose relaybox signature does not verify.

    from relaysig.asgi import VerifyingMiddleware
    app = VerifyingMiddleware(app, secrets=[os.environ["RELAY_WEBHOOK_SECRET"]], paths=["/hooks/"])

The body is read once, verified, and replayed to the application. Requests that fail get 401 with the
reason; bodies over 1 MiB get 413. Only HTTP requests are checked; lifespan and websocket scopes pass
through.
"""

from __future__ import annotations

from relaysig.verify import SignatureError, Verifier

MAX_BODY = 1 << 20


async def _respond(send, status: int, text: str) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
    await send({"type": "http.response.body", "body": text.encode()})


class VerifyingMiddleware:
    def __init__(self, app, secrets, tolerance=None, paths=None, clock=None):
        kwargs = {}
        if tolerance is not None:
            kwargs["tolerance"] = tolerance
        if clock is not None:
            kwargs["clock"] = clock
        self.app = app
        self.verifier = Verifier(secrets, **kwargs)
        self.paths = tuple(paths) if paths else None

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or (self.paths is not None and not scope.get("path", "").startswith(self.paths)):
            await self.app(scope, receive, send)
            return
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > MAX_BODY:
                await _respond(send, 413, "body too large")
                return
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        body = b"".join(chunks)
        headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope.get("headers", [])]
        try:
            self.verifier.verify(headers, body)
        except SignatureError as e:
            await _respond(send, 401, "signature: %s" % e)
            return
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        scope = dict(scope)
        scope.setdefault("state", {})["relaysig_verified"] = True
        await self.app(scope, replay, send)
