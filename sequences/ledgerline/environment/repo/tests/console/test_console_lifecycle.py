import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import accounts, console_accounts, console_lifecycle, settings  # noqa: E402

REASON = "Merchant under investigation for refund abuse, see case notes"


def zero_balances(account_id):
    """Every ledger account holding the merchant's money on `account_id`, at zero (whatever roles the registry has)."""
    return {name: 0 for name in console_accounts.ledger_accounts_of(account_id)}


class RulesTest(unittest.TestCase):
    def merchant(self, **extra):
        return dict({"merchant_id": "mer-example", "status": "active",
                     "accounts": [{"account_id": "example-main"}, {"account_id": "example-eu"}]}, **extra)

    def test_who_may_change_what(self):
        self.assertEqual(console_lifecycle.check_change(self.merchant(), "suspend", "risk"), "suspended")
        with self.assertRaises(console_lifecycle.Refused) as refused:
            console_lifecycle.check_change(self.merchant(), "suspend", "sales-ops")
        self.assertEqual((refused.exception.code, refused.exception.status), ("forbidden", 403))
        with self.assertRaises(console_lifecycle.Refused):
            console_lifecycle.check_change(self.merchant(), "close", "risk")

    def test_changes_start_from_their_statuses(self):
        with self.assertRaises(console_lifecycle.Refused) as refused:
            console_lifecycle.check_change(self.merchant(), "reinstate", "risk")
        self.assertEqual(refused.exception.code, "wrong_status")
        closed = self.merchant(status="closed")
        for change, team in (("suspend", "risk"), ("reinstate", "risk"), ("close", "finance-ops")):
            with self.assertRaises(console_lifecycle.Refused):
                console_lifecycle.check_change(closed, change, team)

    def test_a_record_without_a_status_is_not_active(self):
        record = self.merchant()
        del record["status"]
        self.assertFalse(console_lifecycle.is_payable(record))
        with self.assertRaises(console_lifecycle.Refused):
            console_lifecycle.check_change(record, "suspend", "risk")

    def test_only_the_suspending_team_reinstates(self):
        suspended = self.merchant(status="suspended", suspension={"by": "finance-ops", "at": "2028-01-02T10:00:00Z"})
        with self.assertRaises(console_lifecycle.Refused) as refused:
            console_lifecycle.check_change(suspended, "reinstate", "risk")
        self.assertIn("finance-ops suspended", refused.exception.detail)
        self.assertEqual(console_lifecycle.check_change(suspended, "reinstate", "finance-ops"), "active")

    def test_reasons_say_enough(self):
        with self.assertRaises(console_lifecycle.Refused):
            console_lifecycle.check_reason("fraud")
        with self.assertRaises(console_lifecycle.Refused):
            console_lifecycle.check_reason("   ")
        self.assertEqual(console_lifecycle.check_reason("  contract  ends on   the 31st "), "contract ends on the 31st")

    def test_merchant_money_is_every_merchant_role_of_every_account(self):
        roles = console_lifecycle.merchant_roles()
        self.assertTrue({"merchant_payable", "merchant_pending"} <= set(roles))
        self.assertEqual(set(roles), {role for role in accounts.roles() if role.startswith("merchant_")})
        self.assertNotIn("platform_fees", roles)
        self.assertEqual(console_lifecycle.money_ledger_accounts(self.merchant()), sorted(
            accounts.ledger_account(account, role) for account in ("example-main", "example-eu") for role in roles))

    def test_closure_needs_every_balance_and_all_zero(self):
        merchant = self.merchant()
        zero = {name: 0 for name in console_lifecycle.money_ledger_accounts(merchant)}
        console_lifecycle.check_closure(merchant, zero)
        with self.assertRaises(console_lifecycle.Refused) as refused:
            console_lifecycle.check_closure(merchant, dict(zero, **{"example-eu.payable": 1250}))
        self.assertEqual(refused.exception.code, "money_outstanding")
        partial = dict(zero)
        del partial["example-main.pending"]
        with self.assertRaises(console_lifecycle.Refused) as refused:
            console_lifecycle.check_closure(merchant, partial)
        self.assertEqual(refused.exception.code, "balances_incomplete")

    def test_apply_change_keeps_history(self):
        suspended = console_lifecycle.apply_change(self.merchant(), "suspend", "risk", "2028-01-02T10:00:00Z", REASON, "RSK-88")
        self.assertEqual(suspended["status"], "suspended")
        self.assertEqual(suspended["suspension"]["by"], "risk")
        back = console_lifecycle.apply_change(suspended, "reinstate", "risk", "2028-01-09T10:00:00Z", REASON)
        self.assertNotIn("suspension", back)
        self.assertEqual([step["change"] for step in console_lifecycle.timeline(back)], ["onboarded", "suspend", "reinstate"])
        closed = console_lifecycle.apply_change(back, "close", "finance-ops", "2028-02-01T10:00:00Z", REASON)
        self.assertEqual({a["status"] for a in closed["accounts"]}, {"closed"})


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()
        self.world.merchant("mer-example", accounts=["example-main"])
        self.world.terms("mer-example")

    def tearDown(self):
        self.world.uninstall()

    def test_suspend_and_reinstate_are_audited(self):
        answer = self.world.job("merchant.suspend", {"merchant_id": "mer-example", "reason": REASON, "case": "RSK-88"}, "risk")
        self.assertEqual(answer["status"], 200, answer)
        stored = self.world.stored(settings.MERCHANTS_TABLE, "mer-example")
        self.assertEqual((stored["status"], stored["record_version"]), ("suspended", 1))
        answer = self.world.job("merchant.reinstate", {"merchant_id": "mer-example", "reason": REASON}, "risk")
        self.assertEqual(answer["status"], 200, answer)
        self.assertEqual(answer["body"]["active_holds"], [])
        actions = [row["action"] for row in self.world.audit_of("merchant:mer-example")]
        self.assertEqual(actions, ["merchant.suspended", "merchant.reinstated"])

    def test_reinstating_does_not_lift_holds(self):
        self.world.hold("hold_a1", "mer-example")
        self.world.job("merchant.suspend", {"merchant_id": "mer-example", "reason": REASON}, "finance-ops")
        answer = self.world.job("merchant.reinstate", {"merchant_id": "mer-example", "reason": REASON}, "finance-ops")
        self.assertEqual(answer["body"]["active_holds"], ["hold_a1"])
        self.assertTrue(self.world.stored(settings.HOLDS_TABLE, "hold_a1")["active"])

    def test_refusals_are_answered_not_raised(self):
        answer = self.world.job("merchant.suspend", {"merchant_id": "mer-example", "reason": REASON}, "sales-ops")
        self.assertEqual((answer["status"], answer["body"]["error"]), (403, "forbidden"))
        answer = self.world.job("merchant.suspend", {"merchant_id": "mer-nobody", "reason": REASON}, "risk")
        self.assertEqual((answer["status"], answer["body"]["error"]), (404, "unknown_merchant"))
        answer = self.world.job("merchant.suspend", {"merchant_id": "mer-example", "reason": REASON}, "marketing")
        self.assertEqual((answer["status"], answer["body"]["error"]), (403, "unknown_operator"))
        answer = self.world.job("merchant.rename", {"merchant_id": "mer-example"}, "risk")
        self.assertEqual(answer["status"], 404)
        self.assertEqual(self.world.audit_of("merchant:mer-example"), [])

    def test_close_checks_the_observed_balances(self):
        body = {"merchant_id": "mer-example", "reason": REASON,
                "balances": dict(zero_balances("example-main"), **{"example-main.payable": 410}),
                "observed_at": "2028-03-01T09:00:00Z"}
        answer = self.world.job("merchant.close", body, "finance-ops")
        self.assertEqual((answer["status"], answer["body"]["error"]), (409, "money_outstanding"))
        body["balances"]["example-main.payable"] = 0
        answer = self.world.job("merchant.close", body, "finance-ops")
        self.assertEqual(answer["status"], 200, answer)
        audit = self.world.audit_of("merchant:mer-example")[-1]
        self.assertEqual(audit["detail"]["observed_balances"], body["balances"])

    def test_a_concurrent_change_is_refused(self):
        stale = self.world.stored(settings.MERCHANTS_TABLE, "mer-example")
        self.world.job("merchant.suspend", {"merchant_id": "mer-example", "reason": REASON}, "risk")
        console_fakes.console_handler()
        records, audit = sys.modules["records"], sys.modules["audit"]
        with self.assertRaises(audit.Invalid) as refused:
            records.save("risk", stale, dict(stale, status="suspended"), "merchant.suspended", {})
        self.assertEqual(refused.exception.code, "changed_meanwhile")


if __name__ == "__main__":
    unittest.main()
