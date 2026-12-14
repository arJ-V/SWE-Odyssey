import asyncio
import unittest

from relaysig.asgi import MAX_BODY, VerifyingMiddleware
from relaysig.testing import signed_headers

SECRET = "whsec_YXNnaQ"
T = 1772442000


async def app(scope, receive, send):
    message = await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": message["body"]})


def run(scope, chunks):
    sent = []
    queue = list(chunks)

    async def receive():
        if queue:
            body, more = queue.pop(0)
            return {"type": "http.request", "body": body, "more_body": more}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    mw = VerifyingMiddleware(app, [SECRET], clock=lambda: T, paths=["/hooks"])
    asyncio.run(mw(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body


def scope(headers, path="/hooks"):
    return {"type": "http", "path": path,
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]}


class ASGITest(unittest.TestCase):
    def test_verified_request_reaches_the_app_in_chunks(self):
        body = b'{"chunked": true}'
        status, got = run(scope(signed_headers(body, SECRET, t=T)), [(body[:5], True), (body[5:], False)])
        self.assertEqual(status, 200)
        self.assertEqual(got, body)

    def test_bad_signature(self):
        headers = signed_headers(b"{}", "whsec_other", t=T)
        status, got = run(scope(headers), [(b"{}", False)])
        self.assertEqual(status, 401)
        self.assertIn(b"signature", got)

    def test_too_large(self):
        status, _ = run(scope(signed_headers(b"", SECRET, t=T)), [(b"x" * (MAX_BODY + 1), False)])
        self.assertEqual(status, 413)

    def test_other_paths_pass(self):
        status, _ = run(scope({}, path="/health"), [(b"", False)])
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
