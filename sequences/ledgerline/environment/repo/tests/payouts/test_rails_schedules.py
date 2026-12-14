"""The rail registry (contracts/payout_rails.yaml) and its readers: services/payouts/rails.py and schedules.py."""

import datetime as dt
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payout_fakes  # noqa: E402,F401  (puts the service directories on the path)
import rails  # noqa: E402
import schedules  # noqa: E402

MONDAY = dt.date(2027, 4, 12)
TUESDAY = MONDAY + dt.timedelta(days=1)
FRIDAY = MONDAY + dt.timedelta(days=4)
SATURDAY = MONDAY + dt.timedelta(days=5)


class RegistryTest(unittest.TestCase):
    def test_registry_has_no_problems(self):
        self.assertEqual(rails.problems(), [])

    def test_every_rail_has_a_payment_file_that_files_py_writes(self):
        source = (payout_fakes.REPO / "services" / "payouts" / "files.py").read_text()
        for name in rails.names():
            self.assertIn(f'"{name}"', source, f"files.py does not write rail {name}")
            self.assertIn(rails.payment_file(name), source)

    def test_inbound_prefixes_do_not_overlap(self):
        prefixes = [rails.rail(name)["inbound_prefix"] for name in rails.names()]
        self.assertEqual(len(prefixes), len(set(prefixes)))
        self.assertEqual(rails.inbound_rail("bank/returns/20270413-1.txt"), "bank")
        self.assertEqual(rails.inbound_rail("wallet/acks/2027-04-12.xml"), "platform_wallet")
        self.assertIsNone(rails.inbound_rail("elsewhere/acks/x.txt"))


class RouteTest(unittest.TestCase):
    def test_terms_without_a_rail_go_by_the_default_rail(self):
        self.assertEqual(rails.route(None, "USD"), ("bank", None))
        self.assertEqual(rails.route("", "USD"), ("bank", None))

    def test_a_rail_that_takes_the_currency_is_used_as_named(self):
        self.assertEqual(rails.route("platform_wallet", "USD"), ("platform_wallet", None))

    def test_a_rail_that_does_not_take_the_currency_hands_over_to_its_fallback(self):
        self.assertEqual(rails.route("platform_wallet", "EUR"), ("bank", rails.CURRENCY_FALLBACK))

    def test_an_unlisted_rail_is_passed_through_as_named(self):
        self.assertEqual(rails.route("carrier_pigeon", "USD"), ("carrier_pigeon", rails.NOT_LISTED))

    def test_actions_for_codes(self):
        self.assertEqual(rails.action_for("TM01", "bank"), "resend")
        self.assertEqual(rails.action_for("AC04", "bank"), "merchant_action")
        self.assertEqual(rails.action_for("AM05", "bank"), "finance_review")
        self.assertEqual(rails.action_for("WALLET_RETRY", "platform_wallet"), "resend")
        self.assertEqual(rails.action_for("WALLET_RETRY", "bank"), "finance_review", "a code of another rail")
        self.assertEqual(rails.action_for("ZZ99", "bank"), "finance_review", "a code nobody listed")

    def test_only_finance_decides_on_returns(self):
        self.assertEqual(rails.teams_for("ready"), ["finance-ops"])
        self.assertEqual(rails.teams_for("close"), ["finance-ops"])


class DaysTest(unittest.TestCase):
    def test_bank_moves_money_on_weekdays_only(self):
        self.assertTrue(rails.is_processing_day("bank", FRIDAY))
        self.assertFalse(rails.is_processing_day("bank", SATURDAY))
        self.assertTrue(rails.is_processing_day("platform_wallet", SATURDAY))
        self.assertEqual(rails.next_processing_day("bank", SATURDAY), MONDAY + dt.timedelta(days=7))

    def test_a_file_after_the_cutoff_is_processed_the_next_processing_day(self):
        friday_late = dt.datetime(2027, 4, 16, 16, 0)
        self.assertEqual(rails.processed_on("bank", friday_late), dt.date(2027, 4, 19))
        self.assertEqual(rails.acknowledgement_due("bank", friday_late), dt.date(2027, 4, 20))
        monday_morning = dt.datetime(2027, 4, 12, 6, 4)
        self.assertEqual(rails.processed_on("bank", monday_morning), MONDAY)
        self.assertEqual(rails.acknowledgement_due("bank", monday_morning), TUESDAY)

    def test_returns_window(self):
        self.assertEqual(rails.returns_window_ends("bank", MONDAY), dt.date(2027, 4, 22))
        self.assertEqual(rails.returns_window_ends("platform_wallet", MONDAY), dt.date(2027, 4, 15))


class ScheduleTest(unittest.TestCase):
    def test_weekly_merchants_are_due_on_mondays_daily_ones_on_processing_days(self):
        weekly, daily = {"payout_schedule": "weekly"}, {"payout_schedule": "daily"}
        self.assertTrue(schedules.due_merchant(weekly, MONDAY))
        self.assertFalse(schedules.due_merchant(weekly, TUESDAY))
        for day in (MONDAY, TUESDAY, FRIDAY):
            self.assertTrue(schedules.due_merchant(daily, day), day)
        self.assertFalse(schedules.due_merchant(daily, SATURDAY))

    def test_terms_without_a_schedule_are_weekly_and_an_unknown_one_is_reported(self):
        self.assertEqual(schedules.schedule_of({}), ("weekly", None))
        self.assertEqual(schedules.schedule_of({"payout_schedule": "Daily"}), ("weekly", schedules.UNKNOWN))
        problems = schedules.problems([{"merchant_id": "mer-example", "payout_schedule": "twice a week"},
                                       {"merchant_id": "mer-devshop", "payout_rail": "carrier_pigeon"},
                                       {"merchant_id": "mer-devmarket", "payout_schedule": "daily", "payout_rail": "bank"}])
        self.assertEqual([(p["merchant_id"], p["field"]) for p in problems],
                         [("mer-example", "payout_schedule"), ("mer-devshop", "payout_rail")])

    def test_run_ids_come_from_the_schedule_and_the_day(self):
        self.assertEqual(schedules.run_id("weekly", MONDAY), "2027-04-12")
        self.assertEqual(schedules.run_id("daily", TUESDAY), "daily-2027-04-13")

    def test_a_scheduled_run_names_its_day_and_never_a_future_one(self):
        self.assertEqual(schedules.scheduled_run({"schedule": "weekly"}, MONDAY),
                         {"schedule": "weekly", "date": "2027-04-12", "run_id": "2027-04-12"})
        self.assertEqual(schedules.scheduled_run({"schedule": "daily", "date": "2027-04-13"}, FRIDAY)["run_id"],
                         "daily-2027-04-13")
        with self.assertRaises(schedules.ScheduleError):
            schedules.scheduled_run({"schedule": "weekly", "date": "2027-04-19"}, FRIDAY)
        with self.assertRaises(schedules.ScheduleError):
            schedules.scheduled_run({"schedule": "monthly"}, FRIDAY)
        with self.assertRaises(schedules.ScheduleError, msg="Monday's run is the weekly run"):
            schedules.scheduled_run({"schedule": "daily", "date": "2027-04-12"}, FRIDAY)

    def test_one_rule_starts_each_run(self):
        self.assertEqual([schedules.starting_schedule(MONDAY + dt.timedelta(days=n)) for n in range(7)],
                         ["weekly", "daily", "daily", "daily", "daily", None, None])

    def test_rule_days_match_the_deploy_component_and_the_registry(self):
        source = (payout_fakes.REPO / "deploy" / "components" / "payouts.py").read_text()
        crons = dict((schedule, days) for days, schedule in
                     re.findall(r'"cron\(0 6 \? \* ([A-Z-]+) \*\)", "(\w+)"', source))
        expand = {"MON": ("MON",), "TUE-FRI": ("TUE", "WED", "THU", "FRI")}
        self.assertEqual({name: expand[days] for name, days in crons.items()}, schedules.RULE_DAYS)
        for name, days in schedules.RULE_DAYS.items():
            self.assertTrue(set(days) <= set(schedules.run_days(name)), name)
        started = [day for days in schedules.RULE_DAYS.values() for day in days]
        self.assertEqual(len(started), len(set(started)), "two rules start a run on the same day")


if __name__ == "__main__":
    unittest.main()
