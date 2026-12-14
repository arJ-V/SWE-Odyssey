import unittest

from gktoken import Caveat, CaveatInvalid, inspect

from .support import token


class CaveatTest(unittest.TestCase):
    def test_from_a_mapping(self):
        c = Caveat.of({"scopes": ("orders:read",), "label": "nightly-report"})
        self.assertEqual(c.scopes, ["orders:read"])
        self.assertEqual(c.as_dict(), {"scopes": ["orders:read"], "label": "nightly-report"})

    def test_a_caveat_is_returned_as_is(self):
        c = Caveat(expires_in=60)
        self.assertIs(Caveat.of(c), c)

    def test_unknown_fields_are_named(self):
        with self.assertRaises(CaveatInvalid) as cm:
            Caveat.of({"scope": ["orders:read"], "ttl": 5})
        self.assertIn("scope, ttl", str(cm.exception))

    def test_not_a_mapping(self):
        with self.assertRaises(CaveatInvalid):
            Caveat.of(["orders:read"])  # type: ignore[arg-type]

    def test_prefixes(self):
        for good in ("/", "/t/t-devco/orders", "/t/t-devco/orders/2026"):
            Caveat(prefix=good)
        for bad in ("", "t/x", "/t//x", "/t/x/", "/t/./x", "/t/x/..", "/t/a%2Fb", "/t/x?y=1", "/t/x#f"):
            with self.subTest(bad), self.assertRaises(CaveatInvalid):
                Caveat(prefix=bad)

    def test_labels(self):
        Caveat(label="a")
        Caveat(label="x" * 64)
        for bad in ("", "x" * 65, "two words", "tab\there", "café", 7):
            with self.subTest(bad), self.assertRaises(CaveatInvalid):
                Caveat(label=bad)  # type: ignore[arg-type]

    def test_lifetimes(self):
        Caveat(expires_in=1)
        for bad in (0, -1, 1.0, True, "60"):
            with self.subTest(bad), self.assertRaises(CaveatInvalid):
                Caveat(expires_in=bad)  # type: ignore[arg-type]

    def test_the_request_keeps_what_the_caveat_leaves_out(self):
        parent = inspect(token("root-with-prefix"))
        self.assertEqual(Caveat().to_request(parent), {"scopes": ["orders:read", "orders:write"], "path_prefix": "/t/t-devco/orders"})

    def test_the_request_carries_what_the_caveat_names(self):
        parent = inspect(token("root"))
        body = Caveat(scopes=[], expires_in=30, prefix="/t/t-devco/invoices", label="audit").to_request(parent)
        self.assertEqual(body, {"scopes": [], "expires_in_s": 30, "path_prefix": "/t/t-devco/invoices", "label": "audit"})


if __name__ == "__main__":
    unittest.main()
