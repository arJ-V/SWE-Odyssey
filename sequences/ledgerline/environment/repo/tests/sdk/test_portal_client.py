"""ledgerline_client.PortalClient and pagination: MerchantAPI as a merchant's back office reads it."""

from __future__ import annotations

import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sdk_fakes import FakeApi  # noqa: E402

from ledgerline_client import PortalClient  # noqa: E402

BASE = "https://portal.example/prod"


def portal(api: FakeApi) -> PortalClient:
    return PortalClient(BASE, "mer-example", opener=api.open, sleep=api.sleep, backoff=0.1)


def query_of(url: str) -> dict:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class PortalClientTest(unittest.TestCase):
    def test_every_call_names_the_merchant(self):
        api = FakeApi((200, {"account_id": "example-main", "pending": 5}))
        self.assertEqual(portal(api).balance("example-main")["pending"], 5)
        sent = api.requests[0]
        self.assertEqual((sent["method"], sent["url"]), ("GET", f"{BASE}/accounts/example-main/balance"))
        self.assertEqual(sent["headers"]["x-merchant-id"], "mer-example")
        self.assertIsNone(sent["body"])

    def test_list_parameters_leave_out_what_is_not_given(self):
        api = FakeApi((200, {"payouts": [], "next_cursor": None}))
        portal(api).payouts("example-main", since="2027-04-01", limit=20)
        self.assertEqual(query_of(api.requests[0]["url"]), {"since": "2027-04-01", "limit": "20"})

    def test_reads_are_retried(self):
        api = FakeApi("timeout", (502, {}), (200, {"transactions": [{"seq": 1}]}))
        self.assertEqual(portal(api).transactions("example-main"), [{"seq": 1}])
        self.assertEqual(len(api.requests), 3)

    def test_iterating_follows_cursors(self):
        api = FakeApi((200, {"payouts": [{"payout_ref": "p3"}, {"payout_ref": "p2"}], "next_cursor": "c1"}),
                      (200, {"payouts": [{"payout_ref": "p1"}], "next_cursor": None}))
        refs = [p["payout_ref"] for p in portal(api).iter_payouts("example-main", limit=2)]
        self.assertEqual(refs, ["p3", "p2", "p1"])
        self.assertEqual([query_of(r["url"]).get("cursor") for r in api.requests], [None, "c1"])
        self.assertTrue(all(query_of(r["url"])["limit"] == "2" for r in api.requests))


if __name__ == "__main__":
    unittest.main()
