import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import keys  # noqa: E402


class KeyGrammar(unittest.TestCase):
    def test_round_trip(self):
        key = keys.rendition_key("t-aurora", "ast-1", "preview", "preview.webp")
        self.assertEqual(key, "tenants/t-aurora/assets/ast-1/preview/preview.webp")
        self.assertEqual(keys.parse(key), keys.Key("t-aurora", "ast-1", "preview", "preview.webp"))

    def test_prefixes(self):
        self.assertTrue(keys.rendition_key("t", "a", "k", "f").startswith(keys.asset_prefix("t", "a")))
        self.assertTrue(keys.asset_prefix("t", "a").startswith(keys.tenant_prefix("t")))

    def test_rejects_foreign_keys(self):
        for bad in ("", "uploads/x", "tenants/t/assets/a/original", "tenants//assets/a/original/f"):
            with self.assertRaises(keys.BadKey):
                keys.parse(bad)


class Locations(unittest.TestCase):
    def test_round_trip(self):
        where = keys.location("mv-branding", "posters/a.jpg")
        self.assertEqual(where, "s3://mv-branding/posters/a.jpg")
        self.assertEqual(keys.parse_location(where), ("mv-branding", "posters/a.jpg"))

    def test_refuses_what_is_not_a_location(self):
        for bad in ("", "mv-branding/x", "s3://", "s3://bucket", "s3:///key"):
            with self.assertRaises(keys.BadKey):
                keys.parse_location(bad)


if __name__ == "__main__":
    unittest.main()
