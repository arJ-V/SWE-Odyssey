"""ll-payouts against the fakes: scheduled runs, rails, returned payouts sent again."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payout_fakes  # noqa: E402
import inbound  # noqa: E402
from common import timeutil  # noqa: E402

MONDAY = dt.date(2027, 4, 19)
TUESDAY = MONDAY + dt.timedelta(days=1)


class Base(unittest.TestCase):
    def setUp(self):
        self.world = payout_fakes.World()
        self.addCleanup(self.world.uninstall)
        self.handler = payout_fakes.payouts_handler()
        self.world.merchant("mer-example", accounts=["example-main"])
        self.world.merchant("mer-devshop", accounts=["devshop-main"], schedule="daily")
        self.world.merchant("mer-devmarket", accounts=["devmarket-main", "devmarket-eu"], rail="platform_wallet")
        for account, amount in (("example-main", 50000), ("devshop-main", 7000), ("devmarket-main", 1200),
                                ("devmarket-eu", 0)):
            self.world.balance(f"{account}.payable", amount)

    def run_on(self, day: dt.date, event: dict) -> dict:
        with mock.patch.object(timeutil, "utc_today", return_value=day):
            return self.handler.lambda_handler(event, None)

    def bank_lines(self, run_id: str) -> list[dict]:
        return inbound.parse_payment_file("bank.txt", self.world.s3.text("ll-payout-files", f"runs/{run_id}/bank.txt")).lines

    @staticmethod
    def paid(run: dict) -> dict:
        return {item["account_id"]: item["amount"] for item in run["paid"]}


class ScheduledRunTest(Base):
    def test_the_monday_run_pays_weekly_and_daily_merchants(self):
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertEqual(run["run_id"], "2027-04-19")
        self.assertEqual(run["schedule"], "weekly")
        self.assertEqual(self.paid(run), {"example-main": 50000, "devshop-main": 7000, "devmarket-main": 1200})
        self.assertEqual({r["client_ref"] for r in self.world.payout_requests()},
                         {"payout-2027-04-19-example-main", "payout-2027-04-19-devshop-main", "payout-2027-04-19-devmarket-main"})
        self.assertEqual(self.world.s3.text("ll-payout-files", "runs/2027-04-19/wallet.xml").count("<payout "), 1)

    def test_the_tuesday_run_pays_daily_merchants_only(self):
        run = self.run_on(TUESDAY, {"schedule": "daily"})
        self.assertEqual(run["run_id"], "daily-2027-04-20")
        self.assertEqual(self.paid(run), {"devshop-main": 7000})

    def test_a_run_asked_for_by_name_ignores_schedules(self):
        run = self.run_on(TUESDAY, {"run_id": "manual-1", "merchants": ["mer-example"]})
        self.assertEqual(self.paid(run), {"example-main": 50000})
        self.assertNotIn("schedule", run)

    def test_a_missed_run_is_caught_up_under_its_own_run_id(self):
        run = self.run_on(TUESDAY, {"schedule": "weekly", "date": MONDAY.isoformat()})
        self.assertEqual(run["run_id"], "2027-04-19")
        self.assertIn("payout-2027-04-19-example-main", {r["client_ref"] for r in self.world.payout_requests()})

    def test_held_and_suspended_merchants_are_not_paid(self):
        self.world.hold("hld_test1", "mer-example")
        self.world.merchant("mer-devshop", accounts=["devshop-main"], schedule="daily", status="suspended")
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertEqual(self.paid(run), {"devmarket-main": 1200})
        self.assertEqual(run["held"], [{"merchant_id": "mer-example", "holds": ["hld_test1"]}])

    def test_a_wallet_merchant_in_a_currency_the_wallet_does_not_take_is_paid_by_bank(self):
        # a wallet that takes no currency the ledger trades in (every amount is still formatted in USD)
        rails = self.handler.rails
        wallet = dict(rails.rails()["platform_wallet"], currencies=["XTS"])
        with mock.patch.object(rails, "rails", return_value=dict(rails.rails(), platform_wallet=wallet)):
            run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertEqual({r["account_id"]: r["rail"] for r in run["paid"]}["devmarket-main"], "bank")
        self.assertIn("devmarket-main", {line["account_id"] for line in self.bank_lines("2027-04-19")})


class ResendTest(Base):
    def setUp(self):
        super().setUp()
        self.world.returned("pay_00000000000000000011", "mer-example", "example-main", 3300, status="ready")
        self.world.returned("pay_00000000000000000012", "mer-example", "example-main", 900, status="waiting",
                            reason="AC04", action="merchant_action")
        self.world.returned("pay_00000000000000000013", "mer-devshop", "devshop-main", 450, status="ready")

    def test_ready_returns_go_out_again_in_the_merchants_run(self):
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        sent = {item["return_id"]: item for item in run["resent"]}
        self.assertEqual(sorted(sent), ["pay_00000000000000000011", "pay_00000000000000000013"])
        lines = {line["ref"]: line for line in self.bank_lines("2027-04-19")}
        again = sent["pay_00000000000000000011"]["txn_ref"]
        self.assertTrue(again.startswith("rsd_"))
        self.assertEqual((lines[again]["account_id"], lines[again]["amount"]), ("example-main", 3300))
        row = self.world.dynamodb.row("payout_returns", "pay_00000000000000000011")
        self.assertEqual((row["status"], row["resend_ref"], row["resend_run"]), ("resent", again, "2027-04-19"))
        self.assertEqual(self.world.dynamodb.row("payout_returns", "pay_00000000000000000012")["status"], "waiting")
        self.assertNotIn(again, {r["txn_ref"] for r in self.world.payout_requests()}, "sending again posts nothing")

    def test_the_same_run_asked_for_again_sends_the_same_references(self):
        first = self.run_on(MONDAY, {"schedule": "weekly"})
        second = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertEqual(sorted(i["txn_ref"] for i in first["resent"]), sorted(i["txn_ref"] for i in second["resent"]))
        later = self.run_on(TUESDAY, {"schedule": "daily"})
        self.assertEqual(later["resent"], [], "a return goes out with one run only")

    def test_a_held_merchant_gets_nothing_sent_again(self):
        self.world.hold("hld_test2", "mer-example")
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertNotIn("pay_00000000000000000011", {i["return_id"] for i in run["resent"]})
        self.assertEqual(self.world.dynamodb.row("payout_returns", "pay_00000000000000000011")["status"], "ready")

    def test_an_account_that_owes_waits(self):
        self.world.balance("example-main.pending", -2500)
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertIn({"return_id": "pay_00000000000000000011", "account_id": "example-main", "why": "pending_negative"},
                      run["resend_waiting"])

    def test_a_return_goes_by_the_rail_the_terms_name_now(self):
        self.world.merchant("mer-example", accounts=["example-main"], rail="platform_wallet")
        run = self.run_on(MONDAY, {"schedule": "weekly"})
        self.assertEqual({i["return_id"]: i["rail"] for i in run["resent"]}["pay_00000000000000000011"], "platform_wallet")
        self.assertIn("rsd_", self.world.s3.text("ll-payout-files", "runs/2027-04-19/wallet.xml"))


if __name__ == "__main__":
    unittest.main()
