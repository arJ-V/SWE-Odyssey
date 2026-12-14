"""A WSGI middleware that refuses requests whose relaybox signature does not verify.

    from relaysig.wsgi import VerifyingMiddleware
    app = VerifyingMiddleware(app, secrets=[os.environ["RELAY_WEBHOOK_SECRET"]])

Verified requests reach the application with the body readable again from ``wsgi.input`` and
``environ["relaysig.verified"] = True``; others get 401 with the reason.
"""

from __future__ import annotations

import io

from relaysig.verify import SignatureError, Verifier

MAX_BODY = 1 << 20


def _headers(environ):
    for key, value in environ.items():
        if key.startswith("HTTP_"):
            yield key[5:].replace("_", "-").lower(), value
        elif key in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            yield key.replace("_", "-").lower(), value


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

    def __call__(self, environ, start_response):
        if self.paths is not None and not environ.get("PATH_INFO", "").startswith(self.paths):
            return self.app(environ, start_response)
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            start_response("413 Payload Too Large", [("Content-Type", "text/plain")])
            return [b"body too large"]
        body = environ["wsgi.input"].read(length) if length else b""
        try:
            self.verifier.verify(list(_headers(environ)), body)
        except SignatureError as e:
            start_response("401 Unauthorized", [("Content-Type", "text/plain")])
            return [("signature: %s" % e).encode()]
        environ["wsgi.input"] = io.BytesIO(body)
        environ["relaysig.verified"] = True
        return self.app(environ, start_response)
