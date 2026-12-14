import io
import unittest

from relaysig import canonical, sign
from relaysig.wsgi import VerifyingMiddleware

SECRET = "whsec_d3NnaQ"


def environ(body, signature=True, t=1772442000):
    env = {"PATH_INFO": "/hooks/relay", "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": "application/json",
           "wsgi.input": io.BytesIO(body), "HTTP_X_RELAY_DELIVERY": "dlv_9"}
    if signature:
        env["HTTP_X_RELAY_SIGNATURE"] = "t=%d,v1=%s" % (t, sign(SECRET, canonical("dlv_9", t, [], body)))
    return env


def app(environ, start_response):
    start_response("200 OK", [])
    return [environ["wsgi.input"].read()]


class WSGITest(unittest.TestCase):
    def call(self, env):
        status = []
        out = VerifyingMiddleware(app, [SECRET], clock=lambda: 1772442000)(env, lambda s, h: status.append(s))
        return status[0], b"".join(out)

    def test_verified_request_reaches_the_app_with_its_body(self):
        status, body = self.call(environ(b'{"ok":true}'))
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, b'{"ok":true}')

    def test_unsigned_request_is_refused(self):
        status, body = self.call(environ(b"{}", signature=False))
        self.assertTrue(status.startswith("401"))
        self.assertIn(b"X-Relay-Signature", body)

    def test_other_paths_pass_through(self):
        mw = VerifyingMiddleware(app, [SECRET], paths=["/hooks/"], clock=lambda: 0)
        env = environ(b"{}", signature=False)
        env["PATH_INFO"] = "/health"
        status = []
        mw(env, lambda s, h: status.append(s))
        self.assertEqual(status, ["200 OK"])


if __name__ == "__main__":
    unittest.main()
