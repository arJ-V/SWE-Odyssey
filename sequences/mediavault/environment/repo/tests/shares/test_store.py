"""common/shares.py: the table holds hashes, not tokens; revocation happens once; a use is counted
only on a share that exists; listing pages through the index; the function answers 404 and 500 in
the portal's shape."""

from __future__ import annotations

import json
import re
import unittest

from common import shares
from tests.shares import shares_env
from tests.shares.shares_env import TENANT


class Store(unittest.TestCase):
    def setUp(self):
        self.stack = shares_env.Stack("shares")

    def tearDown(self):
        self.stack.close()

    def make(self, asset_id="ast-1", created_at=100):
        token = shares.new_token()
        share = {"token_hash": shares.token_hash(token), "share_id": shares.new_share_id(), "tenant_id": TENANT,
                 "asset_id": asset_id, "created_at": created_at, "expires_at": created_at + 600}
        shares.create(share)
        return token, share

    def test_tokens_and_ids(self):
        token, share = self.make()
        self.assertRegex(token, r"^[A-Za-z0-9_-]{32}$")
        self.assertRegex(share["share_id"], r"^shr-[0-9a-f]{16}$")
        self.assertEqual(shares.get(shares.token_hash(token))["share_id"], share["share_id"])
        self.assertIsNone(shares.get(shares.token_hash(token + "x")))
        with self.assertRaises(shares.Taken):
            shares.create(share)

    def test_listing_is_per_asset_and_oldest_first(self):
        later = self.make(created_at=300)[1]
        first = self.make(created_at=200)[1]
        self.make(asset_id="ast-2")
        self.assertEqual([s["share_id"] for s in shares.of_asset(TENANT, "ast-1")], [first["share_id"], later["share_id"]])
        self.assertEqual(len(shares.of_asset(TENANT, "ast-2")), 1)
        self.assertEqual(shares.of_asset("t-devnobody", "ast-1"), [])

    def test_revoke_once_and_count_uses_of_existing_shares_only(self):
        _, share = self.make()
        self.assertTrue(shares.revoke(share["token_hash"], 150))
        self.assertFalse(shares.revoke(share["token_hash"], 160))
        self.assertEqual(shares.get(share["token_hash"])["revoked_at"], 150)
        self.assertFalse(shares.revoke("0" * 64, 150))
        shares.record_use(share["token_hash"], 170)
        shares.record_use(share["token_hash"], 180)
        self.assertEqual((shares.get(share["token_hash"])["uses"], shares.get(share["token_hash"])["last_used_at"]), (2, 180))
        shares.record_use("0" * 64, 190)
        self.assertIsNone(shares.get("0" * 64))

    def test_routes_the_function_does_not_answer_and_faults(self):
        status, body, _ = shares_env.answer(self.stack.handler.handler(
            shares_env.request("GET", "/assets/{id}", params={"id": "ast-1"}), None))
        self.assertEqual((status, body["error"]), (404, "no_route"))
        self.stack.dynamo.fail_on["get_item:shares"] = RuntimeError("table unavailable")
        context = type("Context", (), {"aws_request_id": "req-42"})()
        response = self.stack.handler.handler(shares_env.request("GET", "/s/{token}", params={"token": "a" * 32},
                                                                 tenant=None), context)
        self.assertEqual(response["statusCode"], 500)
        self.assertIn("req-42", json.loads(response["body"])["message"])
        self.assertEqual(response["headers"]["X-Request-Id"], "req-42")

    def test_the_module_never_stores_a_token(self):
        source = (shares_env.indexer_env.REPO / "common" / "shares.py").read_text()
        self.assertFalse(re.search(r"[\"']token[\"']\s*:", source))


if __name__ == "__main__":
    unittest.main()
