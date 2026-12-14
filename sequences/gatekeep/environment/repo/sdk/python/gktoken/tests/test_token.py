import json
import unittest

from gktoken import TokenInvalid, inspect, is_token
from gktoken import _b64

from .support import token, vector_tokens


class InspectTest(unittest.TestCase):
    def test_a_root_token(self):
        info = inspect(token("root"))
        self.assertEqual(info.kind, "root")
        self.assertEqual(info.tenant, "t-devco")
        self.assertEqual(info.scopes, ("orders:read", "invoices:read"))
        self.assertIsNone(info.prefix)
        self.assertIsNone(info.parent)
        self.assertEqual(len(info.signature), 32)

    def test_a_child_names_its_parent(self):
        info = inspect(token("child"))
        self.assertEqual(info.kind, "child")
        self.assertEqual(info.parent, "v-root-1")
        self.assertEqual(info.prefix, "/t/t-devco/orders/2026")

    def test_surrounding_whitespace_is_ignored(self):
        self.assertEqual(inspect("  " + token("root") + "\n"), inspect(token("root")))

    def test_expiry_is_by_the_caller_clock(self):
        info = inspect(token("expired"))
        self.assertTrue(info.expired())
        self.assertFalse(info.expired(now=1_600_000_000))
        self.assertFalse(inspect(token("root")).expired())

    def test_has_scope(self):
        info = inspect(token("root-many-scopes"))
        self.assertTrue(info.has_scope("bulk:export"))
        self.assertFalse(info.has_scope("orders:write"))

    def test_as_dict_round_trips_through_json(self):
        for name, t in vector_tokens().items():
            with self.subTest(name):
                self.assertEqual(json.loads(json.dumps(inspect(t["token"]).as_dict())), t["inspect"])

    def test_an_api_key_is_named_as_such(self):
        with self.assertRaises(TokenInvalid) as cm:
            inspect("gkk_t-devco_0123")
        self.assertIn("API key", str(cm.exception))
        self.assertEqual(cm.exception.code, "token_invalid")

    def test_not_a_string(self):
        with self.assertRaises(TokenInvalid):
            inspect(None)  # type: ignore[arg-type]

    def test_a_boolean_expiry_is_not_seconds(self):
        body = _b64.encode(b'{"jti":"x","ten":"t-devco","sub":"s","scp":[],"exp":true}')
        with self.assertRaises(TokenInvalid):
            inspect(f"gk1.{body}.AAAA")

    def test_is_token(self):
        self.assertTrue(is_token(token("root")))
        self.assertFalse(is_token("gk1.x"))


class Base64Test(unittest.TestCase):
    def test_round_trip(self):
        for data in (b"", b"a", b"ab", b"abc", bytes(range(256))):
            self.assertEqual(_b64.decode(_b64.encode(data)), data)

    def test_strict(self):
        for bad in ("YQ==", "a+b/", "a b", "abcde", "é"):
            with self.subTest(bad), self.assertRaises(ValueError):
                _b64.decode(bad)


if __name__ == "__main__":
    unittest.main()
