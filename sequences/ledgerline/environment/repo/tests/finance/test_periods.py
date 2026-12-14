"""Period close through ll-finance-reports (run in the fake Lambda): who may close, what blocks a close,
what a close keeps, reopening, and checking a closed period later."""

import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finance_fakes  # noqa: E402
from common import settings, timeutil  # noqa: E402

PERIOD = "2027-04"
LAST = "2027-04-30"


class PeriodsTest(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        finance_fakes.dev_day(self.world, "2027-04-13")
        # last night's settlement of the 13th, and the month's last settlement
        self.world.settle("mer-devshop", "2027-04-13", "2027-04-14T00:15:00Z")
        self.world.settle("mer-devmarket", "2027-04-13", "2027-04-14T00:15:01Z")
        self.today(dt.date(2027, 5, 2))

    def today(self, day: dt.date) -> None:
        patch = mock.patch.object(timeutil, "utc_today", return_value=day)
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, event: dict) -> dict:
        answer = self.world.lambda_.invoke(FunctionName="ll-finance-reports", Payload=json.dumps(event).encode())
        return json.loads(answer["Payload"].read())

    def close(self, team: str = "finance-ops", period: str = PERIOD) -> dict:
        return self.call({"period": period, "action": "close", "team": team})

    def test_a_clean_month_closes(self):
        answer = self.close()
        row = answer["period"]
        self.assertEqual((row["status"], row["closed_by"]), ("closed", "finance-ops"))
        self.assertEqual(row["transactions"], 12)
        self.assertEqual(row["totals"][0]["difference"], 0)
        self.assertIn(f"reports/close/{PERIOD}/trial-balance.csv", row["reports"])
        self.assertIn(f"reports/close/{PERIOD}/merchant-balances.csv", row["reports"])
        month = self.world.report_json(f"reports/close/{PERIOD}/trial-balance.json")
        self.assertEqual(len(month["days"]), 30)
        balances = self.world.report_json(f"reports/close/{PERIOD}/merchant-balances.json")
        self.assertEqual(balances["day"], LAST)
        stored = self.world.dynamodb.row("finance_periods", PERIOD)
        self.assertEqual(stored["digest"], row["digest"])

    def test_only_finance_ops_closes(self):
        self.assertEqual(self.close("risk")["error"], "forbidden")
        self.assertEqual(self.close("")["error"], "forbidden")
        self.assertIsNone(self.world.dynamodb.row("finance_periods", PERIOD))

    def test_a_month_closes_from_the_day_after_it_ends(self):
        self.today(dt.date(2027, 4, 30))
        self.assertEqual(self.close()["error"], "period_not_ended")
        self.today(dt.date(2027, 5, 1))
        self.assertEqual(self.close()["period"]["status"], "closed")

    def test_a_period_is_a_month(self):
        self.assertEqual(self.close(period="2027-4")["error"], "invalid_period")
        self.assertEqual(self.close(period="2027-13")["error"], "invalid_period")

    def test_closing_twice_is_refused(self):
        self.close()
        self.assertEqual(self.close()["error"], "already_closed")

    def test_a_day_that_does_not_agree_keeps_the_period_open(self):
        self.world.capture("devshop-main", "mer-devshop", 3000, "2027-04-20T10:00:00Z", book=False)
        self.world.settle("mer-devshop", "2027-04-20", "2027-04-21T00:15:00Z")
        answer = self.close()
        self.assertEqual(answer["error"], "checks_failed")
        self.assertEqual(answer["problems"], [{"day": "2027-04-20", "check": "gl_journal", "problem": "differs",
                                               "detail": {"missing_in_gl": 3}}])
        row = self.world.dynamodb.row("finance_periods", PERIOD)
        self.assertEqual(row["status"], "open")
        self.assertEqual(row["last_attempt"]["problem_count"], 1)
        self.assertNotIn(f"reports/close/{PERIOD}/trial-balance.json", self.world.report_keys())

    def test_an_unmapped_day_and_an_unsettled_day_keep_it_open(self):
        self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, "2027-04-21T10:00:00Z")
        self.world.capture("devmarket-eu", "mer-devmarket", 4000, "2027-04-22T10:00:00Z")
        answer = self.close()
        checks = {(p["day"], p["check"]): p["problem"] for p in answer["problems"]}
        self.assertEqual(checks[("2027-04-21", "trial_balance")], "unmapped_types")
        self.assertEqual(checks[("2027-04-22", "settlement")], "needs_review")
        self.assertNotIn(("2027-04-21", "settlement"), checks)

    def test_the_previous_period_must_not_be_left_reopened(self):
        self.world.dynamodb.put("finance_periods", {"period": "2027-03", "status": "reopened", "history": []})
        self.assertEqual(self.close()["error"], "previous_period_open")

    def test_reopen_needs_finance_ops_and_a_reason(self):
        self.close()
        reopen = {"period": PERIOD, "action": "reopen", "team": "finance-ops"}
        self.assertEqual(self.call(reopen)["error"], "reason_required")
        self.assertEqual(self.call(dict(reopen, team="sales-ops", reason="x"))["error"], "forbidden")
        row = self.call(dict(reopen, reason="late processor adjustment for 2027-04-29"))["period"]
        self.assertEqual(row["status"], "reopened")
        self.assertEqual([h["action"] for h in row["history"]], ["close", "reopen"])
        self.assertEqual(self.close()["period"]["status"], "closed")
        self.assertEqual(self.call(dict(reopen, period="2027-02", reason="x"))["error"], "not_closed")

    def test_check_finds_what_was_booked_after_the_close(self):
        self.close()
        check = {"period": PERIOD, "action": "check"}
        self.assertTrue(self.call(check)["check"]["unchanged"])
        # a GL line booked into the closed month afterwards
        self.world.dynamodb.put(settings.GL_JOURNAL_TABLE, {
            "day": "2027-04-15", "line_id": "cap_late:USD:1", "txn_ref": "cap_late", "txn_type": "capture",
            "account": "devshop-main", "gl_account": "1210", "side": "debit", "amount": 10, "currency": "USD"})
        answer = self.call(check)["check"]
        self.assertTrue(answer["unchanged"])
        self.assertEqual(answer["gl_journal_differs"], [{"day": "2027-04-15", "missing_in_ledger": 1}])
        # a transaction dated inside the closed month
        self.world.capture("devshop-main", "mer-devshop", 500, "2027-04-29T10:00:00Z")
        answer = self.call(check)["check"]
        self.assertFalse(answer["unchanged"])
        self.assertEqual(answer["lines_now"], answer["lines_at_close"] + 3)

    def test_check_needs_a_closed_period(self):
        self.assertEqual(self.call({"period": PERIOD, "action": "check"})["error"], "not_closed")

    def test_an_unknown_action(self):
        self.assertEqual(self.call({"period": PERIOD, "action": "delete"})["error"], "invalid_request")


class DailyRunTest(unittest.TestCase):
    def setUp(self):
        self.world = finance_fakes.FinanceWorld()
        self.addCleanup(self.world.uninstall)
        finance_fakes.dev_day(self.world, "2027-04-13")

    def call(self, event: dict) -> dict:
        answer = self.world.lambda_.invoke(FunctionName="ll-finance-reports", Payload=json.dumps(event).encode())
        return json.loads(answer["Payload"].read())

    def test_the_nightly_run_reports_yesterday(self):
        with mock.patch.object(timeutil, "utc_today", return_value=dt.date(2027, 4, 14)):
            answer = self.call({"source": "aws.events", "detail-type": "Scheduled Event"})
        self.assertEqual(answer["day"], "2027-04-13")
        self.assertEqual([r["report"] for r in answer["reports"]], ["trial_balance", "merchant_balances", "settlement",
                                                                     "gl_compare"])
        self.assertEqual(answer["failed"], [])
        for name in ("trial-balance", "journal-by-type", "merchant-balances", "platform-balances", "settlement",
                     "settlement-entries", "gl-differences"):
            self.assertIn(f"reports/2027-04-13/{name}.csv", self.world.report_keys())

    def test_a_refused_report_keeps_no_file_and_the_others_run(self):
        self.world.adjust("devshop-main", "mer-devshop", "goodwill_credit", 300, "2027-04-13T20:00:00Z")
        answer = self.call({"day": "2027-04-13"})
        self.assertEqual(answer["failed"], ["trial_balance"])
        refused = answer["reports"][0]
        self.assertEqual((refused["error"], refused["problems"]), ("unmapped_types",
                                                                     [{"txn_type": "goodwill_credit", "transactions": 1}]))
        self.assertNotIn("reports/2027-04-13/trial-balance.csv", self.world.report_keys())
        self.assertIn("reports/2027-04-13/settlement.csv", self.world.report_keys())

    def test_one_report_for_one_merchant(self):
        answer = self.call({"report": "settlement", "day": "2027-04-12", "merchant": "mer-devshop"})
        self.assertEqual(answer["statuses"], {"settled": 1})
        self.assertEqual(answer["keys"][0], "reports/2027-04-12/mer-devshop/settlement.json")
        answer = self.call({"report": "trial_balance", "day": "2027-04-12", "merchant": "mer-devshop"})
        self.assertEqual(answer["keys"][0], "reports/2027-04-12/trial-balance.json")

    def test_bad_requests(self):
        self.assertEqual(self.call({"day": "13 April"})["error"], "invalid_request")
        self.assertEqual(self.call({"day": "2027-02-30"})["error"], "invalid_request")
        self.assertEqual(self.call({"report": "profit_and_loss", "day": "2027-04-13"})["error"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
