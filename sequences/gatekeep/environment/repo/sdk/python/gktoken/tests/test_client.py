import json
import os
import socket
import unittest
from unittest import mock

import gktoken
from gktoken import Client, GatewayError, TokenInvalid, CaveatInvalid
from gktoken.client import DEFAULT_GATEWAY

from .support import FakeGateway, house_error, token


class ClientTest(unittest.TestCase):
    def test_attenuate_posts_the_request_with_the_parent_as_bearer(self):
        with FakeGateway() as gw:
            child = Client(gw.url).attenuate(token("root"), {"scopes": ["orders:read"], "label": "nightly-report"})
        self.assertEqual(child, "gk1.child.sig")
        method, path, headers, _ = gw.requests[0]
        self.assertEqual((method, path), ("POST", "/v1/tokens/child"))
        self.assertEqual(headers["Authorization"], "Bearer " + token("root"))
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertTrue(headers["User-Agent"].startswith("gktoken-python/"))
        self.assertEqual(gw.last_body(), {"scopes": ["orders:read"], "label": "nightly-report"})

    def test_the_child_is_returned_as_the_gateway_minted_it(self):
        with FakeGateway() as gw:
            gw.answer = (200, json.dumps({"token": "anything~the.gateway-says"}).encode())
            self.assertEqual(Client(gw.url).attenuate(token("root"), {}), "anything~the.gateway-says")

    def test_a_refusal_carries_the_gateway_code(self):
        with FakeGateway() as gw:
            gw.answer = (401, house_error("token_expired", "The token has expired.", "c-42"))
            with self.assertRaises(GatewayError) as cm:
                Client(gw.url).attenuate(token("root"), {})
        e = cm.exception
        self.assertEqual((e.code, e.status, e.correlation_id), ("token_expired", 401, "c-42"))
        self.assertIn("correlation id c-42", str(e))

    def test_an_answer_that_is_not_a_house_error(self):
        with FakeGateway() as gw:
            gw.answer = (502, b"<html>bad gateway</html>")
            with self.assertRaises(GatewayError) as cm:
                Client(gw.url).attenuate(token("root"), {})
        self.assertEqual((cm.exception.code, cm.exception.status), ("bad_response", 502))

    def test_an_answer_without_a_token(self):
        with FakeGateway() as gw:
            gw.answer = (200, b'{"child": "x"}')
            with self.assertRaises(GatewayError) as cm:
                Client(gw.url).attenuate(token("root"), {})
        self.assertEqual(cm.exception.code, "bad_response")

    def test_an_answer_that_is_not_json(self):
        with FakeGateway() as gw:
            gw.answer = (200, b"ok")
            with self.assertRaises(GatewayError) as cm:
                Client(gw.url).attenuate(token("root"), {})
        self.assertEqual(cm.exception.code, "bad_response")

    def test_an_unreachable_gateway(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with self.assertRaises(GatewayError) as cm:
            Client(f"http://127.0.0.1:{port}", timeout=2).attenuate(token("root"), {})
        self.assertEqual(cm.exception.code, "gateway_unreachable")
        self.assertIsNone(cm.exception.status)

    def test_nothing_is_sent_for_a_bad_parent_or_caveat(self):
        with FakeGateway() as gw:
            with self.assertRaises(TokenInvalid):
                Client(gw.url).attenuate("gkk_t-devco_0123", {})
            with self.assertRaises(CaveatInvalid):
                Client(gw.url).attenuate(token("root"), {"expires_in": 0})
        self.assertEqual(gw.requests, [])


class DefaultClientTest(unittest.TestCase):
    def test_the_environment_names_the_gateway(self):
        with FakeGateway() as gw, mock.patch.dict(os.environ, {"GK_GATEWAY": gw.url + "/"}):
            self.assertEqual(gktoken.default_client().gateway, gw.url)
            self.assertEqual(gktoken.attenuate(token("child"), {"label": "subcontractor"}), "gk1.child.sig")
            self.assertEqual(gw.last_body(), {"scopes": ["orders:read"], "path_prefix": "/t/t-devco/orders/2026", "label": "subcontractor"})

    def test_without_the_environment_the_workstation_gateway(self):
        env = {k: v for k, v in os.environ.items() if k != "GK_GATEWAY"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(gktoken.default_client().gateway, DEFAULT_GATEWAY)

    def test_an_explicit_client_wins(self):
        with FakeGateway() as gw:
            gktoken.attenuate(token("root"), {}, client=Client(gw.url))
        self.assertEqual(len(gw.requests), 1)


if __name__ == "__main__":
    unittest.main()
