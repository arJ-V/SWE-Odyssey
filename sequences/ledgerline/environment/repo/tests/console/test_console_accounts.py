import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import console_accounts, settings  # noqa: E402


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.merchants = [{"merchant_id": "mer-example", "status": "active", "accounts": [{"account_id": "example-main"}]},
                          {"merchant_id": "mer-other", "status": "closed",
                           "accounts": [{"account_id": "other-main", "status": "closed"}]}]

    def check(self, account_id, **overrides):
        options = dict(kyc_block=None, timezone=None, operator="onboarding")
        options.update(overrides)
        console_accounts.check_open(self.merchants[0], account_id, self.merchants, **options)

    def test_ids(self):
        self.check("example-eu")
        for bad in ("Example-EU", "ex", "example_eu", "platform", "platform-eu", "test-shop"):
            with self.assertRaises(console_accounts.Refused, msg=bad):
                self.check(bad)

    def test_ids_are_never_reused_even_from_closed_merchants(self):
        with self.assertRaises(console_accounts.Refused) as refused:
            self.check("other-main")
        self.assertEqual(refused.exception.code, "account_exists")

    def test_kyc_and_status_block(self):
        with self.assertRaises(console_accounts.Refused) as refused:
            self.check("example-eu", kyc_block="its KYC review was rejected")
        self.assertEqual(refused.exception.code, "kyc_blocks")
        self.merchants[0]["status"] = "suspended"
        with self.assertRaises(console_accounts.Refused) as refused:
            self.check("example-eu")
        self.assertEqual(refused.exception.code, "wrong_status")

    def test_limit_counts_open_accounts_only(self):
        self.merchants[0]["accounts"] = [{"account_id": f"example-{n}"} for n in range(console_accounts.MAX_ACCOUNTS)]
        with self.assertRaises(console_accounts.Refused):
            self.check("example-new")
        self.merchants[0]["accounts"][0]["status"] = "closed"
        self.check("example-new")

    def test_time_zones(self):
        self.check("example-eu", timezone="Europe/Berlin", operator="sales-ops")
        with self.assertRaises(console_accounts.Refused):
            self.check("example-eu", timezone="Berlin", operator="sales-ops")
        with self.assertRaises(console_accounts.Refused):
            self.check("example-eu", timezone="Europe/Berlin", operator="onboarding")
        self.assertTrue(console_accounts.valid_timezone("UTC"))
        self.assertFalse(console_accounts.valid_timezone("GMT+1"))

    def test_close_rules(self):
        merchant = {"merchant_id": "mer-example", "accounts": [{"account_id": "example-main"}, {"account_id": "example-eu"}]}
        zero = {name: 0 for name in console_accounts.ledger_accounts_of("example-eu")}
        console_accounts.check_close(merchant, "example-eu", zero)
        with self.assertRaises(console_accounts.Refused) as refused:
            console_accounts.check_close(merchant, "example-eu", dict(zero, **{"example-eu.pending": 99}))
        self.assertEqual(refused.exception.code, "money_outstanding")
        merchant["accounts"][0]["status"] = "closed"
        with self.assertRaises(console_accounts.Refused) as refused:
            console_accounts.check_close(merchant, "example-eu", zero)
        self.assertEqual(refused.exception.code, "last_account")


class AccountJobsTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()
        self.world.merchant("mer-example", accounts=["example-main"], channel="sales", currency="USD")
        self.world.terms("mer-example")

    def tearDown(self):
        self.world.uninstall()

    def test_open_with_and_without_a_zone(self):
        answer = self.world.job("account.open", {"merchant_id": "mer-example", "account_id": "example-eu",
                                                 "timezone": "Europe/Berlin"}, "sales-ops")
        self.assertEqual(answer["status"], 201, answer)
        self.assertEqual(self.world.ssm.parameters[settings.timezone_parameter("example-eu")], "Europe/Berlin")
        answer = self.world.job("account.open", {"merchant_id": "mer-example", "account_id": "example-pop"}, "onboarding")
        self.assertEqual((answer["body"]["timezone"], answer["body"]["timezone_source"]), ("Europe/London", "merchant"))
        self.assertNotIn(settings.timezone_parameter("example-pop"), self.world.ssm.parameters)
        stored = self.world.stored(settings.MERCHANTS_TABLE, "mer-example")
        self.assertEqual([a["account_id"] for a in stored["accounts"]], ["example-main", "example-eu", "example-pop"])
        self.assertEqual(stored["accounts"][1]["opened_by"], "sales-ops")

    def test_the_account_trades_in_the_terms_currency(self):
        self.world.terms("mer-example", currency="EUR")
        answer = self.world.job("account.open", {"merchant_id": "mer-example", "account_id": "example-eu"}, "onboarding")
        self.assertEqual(answer["body"]["account"]["currency"], "EUR")

    def test_open_refused_for_an_id_in_use(self):
        self.world.merchant("mer-neighbour", accounts=["neighbour-main"])
        answer = self.world.job("account.open", {"merchant_id": "mer-example", "account_id": "neighbour-main"}, "onboarding")
        self.assertEqual((answer["status"], answer["body"]["error"]), (409, "account_exists"))

    def test_close_an_account(self):
        self.world.job("account.open", {"merchant_id": "mer-example", "account_id": "example-eu"}, "onboarding")
        body = {"merchant_id": "mer-example", "account_id": "example-eu", "reason": "merchant left the EU market",
                "balances": {name: 0 for name in console_accounts.ledger_accounts_of("example-eu")}}
        self.assertEqual(self.world.job("account.close", body, "onboarding")["status"], 403)
        answer = self.world.job("account.close", body, "finance-ops")
        self.assertEqual(answer["body"]["open_accounts"], ["example-main"])
        self.assertEqual(self.world.job("account.close", body, "finance-ops")["body"]["error"], "already_closed")


if __name__ == "__main__":
    unittest.main()
