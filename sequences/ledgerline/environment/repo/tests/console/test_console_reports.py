import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_fakes  # noqa: E402
from common import console_reports  # noqa: E402

AS_OF = dt.date(2028, 3, 2)


def hold(hold_id, merchant_id, placed_at, placed_by="finance-ops", active=True, lifted_at=None, updated_at=None):
    row = {"hold_id": hold_id, "merchant_id": merchant_id, "placed_at": placed_at, "placed_by": placed_by,
           "active": active, "updated_at": updated_at or lifted_at or placed_at, "reason": "..."}
    if lifted_at:
        row["lifted_at"] = lifted_at
    return row


HOLDS = [
    hold("hold_1", "mer-alpha", "2028-02-20T09:00:00Z"),
    hold("hold_2", "mer-alpha", "2027-10-01T09:00:00Z", placed_by="risk"),
    hold("hold_3", "mer-beta", "2028-02-10T09:00:00Z", active=False, lifted_at="2028-02-14T16:00:00Z"),
    hold("hold_4", "mer-gamma", "2028-01-05T09:00:00Z", active=False, lifted_at="2028-02-25T16:00:00Z"),
    hold("hold_5", "mer-delta", "2028-02-27T09:00:00Z", placed_by="risk", updated_at="2028-03-01T09:00:00Z"),
]
MERCHANTS = [{"merchant_id": m, "name": m[4:].title(), "status": "active", "accounts": []}
             for m in ("mer-alpha", "mer-beta", "mer-gamma", "mer-delta")]


class FrozenTest(unittest.TestCase):
    def test_held_merchants_and_why(self):
        rows = console_reports.frozen(MERCHANTS, HOLDS, {"mer-alpha": {"alpha-main.payable": 8800}}, AS_OF)
        self.assertEqual([row["merchant_id"] for row in rows], ["mer-alpha", "mer-delta"])
        alpha = rows[0]
        self.assertEqual(alpha["why"], ["held"])
        self.assertEqual([h["hold_id"] for h in alpha["holds"]], ["hold_2", "hold_1"])
        self.assertEqual(alpha["teams"], ["finance-ops", "risk"])
        self.assertEqual(alpha["frozen_since"], "2027-10-01T09:00:00Z")
        self.assertEqual(alpha["waiting"], {"alpha-main.payable": 8800})

    def test_a_lifted_hold_frees_the_merchant(self):
        rows = console_reports.frozen(MERCHANTS, HOLDS, {}, AS_OF)
        self.assertNotIn("mer-beta", [row["merchant_id"] for row in rows])

    def test_suspended_and_closed(self):
        merchants = MERCHANTS + [
            {"merchant_id": "mer-eps", "status": "suspended", "accounts": [],
             "suspension": {"at": "2028-02-01T08:00:00Z", "by": "risk"}},
            {"merchant_id": "mer-zeta", "status": "closed", "accounts": []}]
        rows = {row["merchant_id"]: row for row in console_reports.frozen(merchants, HOLDS, {}, AS_OF)}
        self.assertEqual(rows["mer-eps"]["why"], ["suspended"])
        self.assertEqual(rows["mer-eps"]["teams"], ["risk"])
        self.assertNotIn("mer-zeta", rows)


class HoldReportTest(unittest.TestCase):
    def test_by_team(self):
        report = console_reports.hold_report(HOLDS, dt.date(2028, 2, 1), dt.date(2028, 2, 28), AS_OF)
        finance, risk = report["by_team"]["finance-ops"], report["by_team"]["risk"]
        self.assertEqual((finance["placed"], finance["lifted"], finance["active"]), (2, 2, 1))
        self.assertEqual((finance["median_days_to_lift"], finance["longest_days_to_lift"]), (4, 51))
        self.assertEqual((risk["placed"], risk["lifted"], risk["active"]), (1, 0, 2))
        self.assertIsNone(risk["median_days_to_lift"])

    def test_ages_and_untouched(self):
        report = console_reports.hold_report(HOLDS, dt.date(2028, 2, 1), dt.date(2028, 2, 28), AS_OF)
        self.assertEqual([row["hold_id"] for row in report["active"]], ["hold_2", "hold_1", "hold_5"])
        self.assertEqual(report["active_by_age"], {"0-7 days": 1, "8-30 days": 1, "31-90 days": 0, "over 90 days": 1})
        self.assertEqual([row["hold_id"] for row in report["stale"]], ["hold_2"])

    def test_held_on_a_day(self):
        self.assertEqual(console_reports.held_on(HOLDS, dt.date(2028, 2, 12)),
                         {"mer-alpha": ["hold_2"], "mer-beta": ["hold_3"], "mer-gamma": ["hold_4"]})
        self.assertEqual(console_reports.held_on(HOLDS, dt.date(2028, 2, 14)),
                         {"mer-alpha": ["hold_2"], "mer-gamma": ["hold_4"]})


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.world = console_fakes.World()

    def tearDown(self):
        self.world.uninstall()

    def test_money_is_read_for_skipped_merchants_only(self):
        self.world.merchant("mer-alpha", accounts=["alpha-main"])
        self.world.merchant("mer-beta", accounts=["beta-main"])
        self.world.hold("hold_1", "mer-alpha")
        self.world.balance("alpha-main.payable", 8800)
        self.world.balance("alpha-main.pending", 0)
        self.world.balance("beta-main.payable", 120)
        merchants, holds, money = console_reports.load()
        self.assertEqual(len(merchants), 2)
        self.assertEqual(money, {"mer-alpha": {"alpha-main.payable": 8800}})


if __name__ == "__main__":
    unittest.main()
