"""The merchant portal's lists (services/portal/portal_*.py, docs/api-portal.md), on in-memory AWS."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import portal_fakes  # noqa: E402
from common import posting_rules, settings  # noqa: E402

M, A = "mer-example", "example-main"


class PortalCase(unittest.TestCase):
    def setUp(self):
        self.world = portal_fakes.World()
        self.world.merchant(M, accounts=(A, "example-eu"))
        self.world.merchant("mer-devshop", accounts=("devshop-main",))

    def tearDown(self):
        self.world.uninstall()


class RoutingTest(PortalCase):
    def test_other_merchants_account_is_refused(self):
        for resource in ("/accounts/{account_id}/payouts", "/accounts/{account_id}/refunds",
                         "/accounts/{account_id}/disputes", "/accounts/{account_id}/statements"):
            status, body = self.world.get(resource, merchant="mer-devshop", account_id=A)
            self.assertEqual((status, body), (403, {"error": "not_your_account"}), resource)


    def test_first_routes_are_served_by_the_handler(self):
        self.world.balance(f"{A}.pending", 1200)
        self.world.balance(f"{A}.payable", 300)
        status, body = self.world.get("/accounts/{account_id}/balance", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        self.assertEqual((body["pending"], body["payable"], body["paidout"]), (1200, 300, 0))
        self.assertEqual(self.world.get("/nowhere", merchant=M)[0], 404)


    def test_bad_query_parameters_are_400(self):
        for query in ({"limit": "0"}, {"limit": "x"}, {"limit": "201"}, {"since": "2027-13-01"}, {"since": "yesterday"},
                      {"since": "2027-04-10", "until": "2027-04-01"}, {"cursor": "not-a-cursor"}):
            status, body = self.world.get("/accounts/{account_id}/payouts", merchant=M, query=query, account_id=A)
            self.assertEqual(status, 400, query)
            self.assertIn(body["error"], ("invalid_request", "invalid_cursor"))


class PayoutsTest(PortalCase):
    def test_newest_first_with_run_ids(self):
        first = self.world.payout(A, M, 5000, posted_at="2027-04-05T06:00:02Z", run_id="weekly-2027-04-05")
        second = self.world.payout(A, M, 7000, posted_at="2027-04-12T06:00:02Z", run_id="weekly-2027-04-12")
        self.world.payout("example-eu", M, 900, posted_at="2027-04-12T06:00:03Z", run_id="weekly-2027-04-12")
        status, body = self.world.get("/accounts/{account_id}/payouts", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        self.assertEqual([p["payout_ref"] for p in body["payouts"]], [second, first])
        self.assertEqual(body["payouts"][0]["run_id"], "weekly-2027-04-12")
        self.assertEqual(body["payouts"][0]["amount"], 7000)
        self.assertEqual(body["currency"], "USD")
        self.assertIsNone(body["next_cursor"])

    def test_pages_follow_the_cursor_without_gaps_or_repeats(self):
        refs = [self.world.payout(A, M, 100 + n, posted_at=f"2027-04-{n + 1:02d}T06:00:00Z", run_id=f"r{n}") for n in range(7)]
        seen, cursor = [], None
        while True:
            query = {"limit": "3"}
            if cursor:
                query["cursor"] = cursor
            status, body = self.world.get("/accounts/{account_id}/payouts", merchant=M, query=query, account_id=A)
            self.assertEqual(status, 200)
            self.assertLessEqual(len(body["payouts"]), 3)
            seen += [p["payout_ref"] for p in body["payouts"]]
            cursor = body["next_cursor"]
            if not cursor:
                break
        self.assertEqual(seen, list(reversed(refs)))


    def test_a_returned_payout_is_marked_from_its_note(self):
        ref = self.world.payout(A, M, 4000, posted_at="2027-04-05T06:00:00Z")
        for row in self.world.dynamodb.rows(settings.ENTRIES_TABLE):
            if row["txn_ref"] == ref and row["account_id"] == f"{A}.paidout":
                row["note"] = f"payout returned by bank on 2027-04-07: AC04 (account closed); payout_returns {ref}"
                self.world.dynamodb.put(settings.ENTRIES_TABLE, row)
        body = self.world.get("/accounts/{account_id}/payouts", merchant=M, account_id=A)[1]
        self.assertTrue(body["payouts"][0]["returned"])
        self.assertEqual(body["payouts"][0]["return_id"], ref)
        self.assertNotIn("note", body["payouts"][0])


class RefundsTest(PortalCase):
    REVERSAL = {"legs": [{"role": "processor_clearing", "side": "credit", "amount": "gross"},
                         {"role": "merchant_pending", "side": "debit", "amount": "gross - fee"},
                         {"role": "platform_fees", "side": "debit", "amount": "fee"}]}

    def test_enabled_follows_the_posting_rules(self):
        status, body = self.world.get("/accounts/{account_id}/refunds", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        self.assertEqual((body["enabled"], body["refunds"]), (bool(portal_fakes.portal().portal_refunds.refund_types()), []))


    def test_refunds_from_their_entries(self):
        with portal_fakes.posting_rules_with(rules={"example_reversal": self.REVERSAL}):
            self.assertIn("example_reversal", posting_rules.rules())
            cap = "cap_00000000000000000001"
            for ref, gross, fee, day in (("rf_1", 400, 6, "2027-04-08"), ("rf_2", 600, 9, "2027-04-09")):
                when = f"{day}T10:00:00Z"
                self.world.entry(f"{A}.clearing", ref, "example_reversal", "credit", gross, when, capture_ref=cap,
                                 client_ref=f"rma-{ref}")
                self.world.entry(f"{A}.pending", ref, "example_reversal", "debit", gross - fee, when, capture_ref=cap)
                self.world.entry(f"{A}.fees", ref, "example_reversal", "debit", fee, when, capture_ref=cap)
            self.world.entry(f"{A}.clearing", "cap_00000000000000000002", "capture", "debit", 900, "2027-04-09T11:00:00Z")
            status, body = self.world.get("/accounts/{account_id}/refunds", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        self.assertTrue(body["enabled"])
        self.assertEqual([r["refund_ref"] for r in body["refunds"]], ["rf_2", "rf_1"])
        newest = body["refunds"][0]
        self.assertEqual((newest["amount"], newest["fee_returned"], newest["debited"]), (600, 9, 591))
        self.assertEqual((newest["capture_ref"], newest["client_ref"]), (cap, "rma-rf_2"))
        self.assertNotIn("payer", " ".join(newest))


class DisputesTest(PortalCase):
    @staticmethod
    def rules(held: str) -> dict:
        return {
            "example_hold": {"legs": [{"role": "merchant_pending", "side": "debit", "amount": "amount"},
                                      {"role": held, "side": "credit", "amount": "amount"}]},
            "example_release": {"legs": [{"role": held, "side": "debit", "amount": "amount"},
                                         {"role": "merchant_pending", "side": "credit", "amount": "amount"}]},
            "example_loss": {"legs": [{"role": held, "side": "debit", "amount": "amount"},
                                      {"role": "processor_clearing", "side": "credit", "amount": "amount"},
                                      {"role": "merchant_pending", "side": "debit", "amount": "fee"},
                                      {"role": "platform_fees", "side": "credit", "amount": "fee"}]},
        }

    def platform_with_holds(self):
        """The posting rules with example dispute postings on the role whose suffix is `held` (one is
        added when the rules have none)."""
        held = portal_fakes.portal().portal_disputes.held_role()
        roles = {} if held else {"merchant_example_held": "held"}
        return portal_fakes.posting_rules_with(roles=roles, rules=self.rules(held or "merchant_example_held"))

    def _post(self, ref: str, txn_type: str, amount: int, when: str, dispute: str, fee: int = 0) -> None:
        attrs = {"dispute_id": dispute, "capture_ref": f"cap_{dispute}"}
        if txn_type == "example_hold":
            self.world.entry(f"{A}.pending", ref, txn_type, "debit", amount, when, **attrs)
            self.world.entry(f"{A}.held", ref, txn_type, "credit", amount, when, **attrs)
        elif txn_type == "example_release":
            self.world.entry(f"{A}.held", ref, txn_type, "debit", amount, when, **attrs)
            self.world.entry(f"{A}.pending", ref, txn_type, "credit", amount, when, **attrs)
        else:
            self.world.entry(f"{A}.held", ref, txn_type, "debit", amount, when, **attrs)
            self.world.entry(f"{A}.clearing", ref, txn_type, "credit", amount, when, **attrs)
            if fee:
                self.world.entry(f"{A}.pending", ref, txn_type, "debit", fee, when, **attrs)
                self.world.entry(f"{A}.fees", ref, txn_type, "credit", fee, when, **attrs)

    def test_empty_state_follows_the_posting_rules(self):
        status, body = self.world.get("/accounts/{account_id}/disputes", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        enabled = portal_fakes.portal().portal_disputes.held_role() is not None
        self.assertEqual((body["enabled"], body["disputes"], body["open"], body["held"]), (enabled, [], 0, 0))

    def test_open_won_and_lost_from_the_legs(self):
        with self.platform_with_holds():
            self._post("dh_1", "example_hold", 2500, "2027-04-02T10:00:00Z", "dp_one")
            self._post("dh_2", "example_hold", 1000, "2027-04-03T10:00:00Z", "dp_two")
            self._post("dh_3", "example_hold", 700, "2027-04-04T10:00:00Z", "dp_three")
            self._post("dr_2", "example_release", 1000, "2027-04-10T10:00:00Z", "dp_two")
            self._post("dl_3", "example_loss", 700, "2027-04-11T10:00:00Z", "dp_three", fee=1500)
            status, body = self.world.get("/accounts/{account_id}/disputes", merchant=M, account_id=A)
            by_id = {d["dispute_id"]: d for d in body["disputes"]}
            self.assertEqual(status, 200)
            self.assertTrue(body["enabled"])
            self.assertEqual((by_id["dp_one"]["status"], by_id["dp_one"]["held"]), ("open", 2500))
            self.assertEqual((by_id["dp_two"]["status"], by_id["dp_two"]["held"], by_id["dp_two"]["fee"]), ("won", 0, 0))
            self.assertEqual((by_id["dp_three"]["status"], by_id["dp_three"]["fee"]), ("lost", 1500))
            self.assertEqual(by_id["dp_three"]["decided_at"], "2027-04-11T10:00:00Z")
            self.assertEqual([d["dispute_id"] for d in body["disputes"]], ["dp_three", "dp_two", "dp_one"])
            self.assertEqual((body["open"], body["held"]), (1, 2500))
            status, only_open = self.world.get("/accounts/{account_id}/disputes", merchant=M, query={"status": "open"},
                                               account_id=A)
            self.assertEqual([d["dispute_id"] for d in only_open["disputes"]], ["dp_one"])
            self.assertEqual(self.world.get("/accounts/{account_id}/disputes", merchant=M, query={"status": "x"},
                                            account_id=A)[0], 400)


class StatementsTest(PortalCase):
    def test_one_row_per_day_newest_rendering(self):
        self.world.statement_object(A, "2027-04-12", "aaaaaaaa", modified="2027-04-13T00:05:00Z")
        self.world.statement_object(A, "2027-04-12", "bbbbbbbb", modified="2027-04-13T09:30:00Z")
        self.world.statement_object(A, "2027-04-13", "cccccccc")
        self.world.statement_object("example-eu", "2027-04-13", "dddddddd")
        status, body = self.world.get("/accounts/{account_id}/statements", merchant=M, account_id=A)
        self.assertEqual(status, 200)
        self.assertEqual([s["date"] for s in body["statements"]], ["2027-04-13", "2027-04-12"])
        day = body["statements"][1]
        self.assertEqual(day["json_key"], f"statements/{A}/2027-04-12-bbbbbbbb.json")
        self.assertEqual(day["csv_key"], f"statements/{A}/2027-04-12-bbbbbbbb.csv", "each kind has its own digest")
        self.assertEqual(day["renderings"], 2)
        self.assertEqual(day["built_at"], "2027-04-13T09:30:00Z")


    def test_keys_read_as_ll_statements_writes_them(self):
        statements = portal_fakes.portal().portal_statements
        sys.path.insert(0, str(portal_fakes.REPO / "services" / "statements"))
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("statements_store_under_test",
                                                          portal_fakes.REPO / "services" / "statements" / "store.py")
            store = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(store)
        finally:
            sys.path.pop(0)
        import inspect
        arguments = [A, "2027-04-12", "json", b'{"lines": []}'][:len(inspect.signature(store.key_for).parameters)]
        key = store.key_for(*arguments)
        parsed = statements.parse_key(key)
        self.assertIsNotNone(parsed, f"the statement list does not read {key}, a key ll-statements writes")
        self.assertEqual((parsed["account"], parsed["date"], parsed["ext"]), (A, "2027-04-12", "json"))


if __name__ == "__main__":
    unittest.main()
