"""The usage report counts what records hold, kind by kind from the registry; billing takes the
tenant record's figure and says where it came from; the actions keep to one tenant where they show
figures."""

from __future__ import annotations

import unittest

from tests.billing import billing_env as env


class Usage(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        import usage
        self.usage = usage
        from common import profiles
        self.registry = profiles.load_all

    def tearDown(self):
        self.stack.close()

    def test_an_asset_holds_its_original_and_the_renditions_its_record_names(self):
        record = env.asset(state="ready")
        kinds = sorted(record["rendition_sizes"])
        held = self.usage.held(record, self.registry())
        self.assertEqual(held, dict({"original": 20016}, **{k: 1000 for k in kinds}))
        field = self.registry()[kinds[0]]["catalog_field"]
        del record[field]                                   # a size without its file is not held
        self.assertNotIn(kinds[0], self.usage.held(record, self.registry()))

    def test_kinds_come_from_the_registry(self):
        field = self.stack.profiles.add("storyboard")
        record = env.asset(state="ready", **{field: "file/sb"})
        record["rendition_sizes"]["storyboard"] = 777
        self.assertEqual(self.usage.held(record, self.registry())["storyboard"], 777)
        gone = sorted(k for k in self.registry() if k != "storyboard")[0]
        self.stack.profiles.remove(gone)
        self.assertNotIn(gone, self.usage.held(record, self.registry()))

    def test_every_state_is_counted_and_shown(self):
        records = [env.asset(state="ready"), env.asset(state="failed", kinds=()), env.asset(state="rendering", kinds=()),
                   env.asset(state="uploaded", kinds=(), size_bytes=None)]
        found = self.usage.tenant_usage(env.TENANT, records, self.registry())
        self.assertEqual(found["assets"], 4)
        self.assertEqual(set(found["by_state"]), {"ready", "failed", "rendering", "uploaded"})
        self.assertEqual(found["by_state"]["uploaded"], {"assets": 1, "bytes": 0})
        self.assertEqual(found["used_bytes"], sum(s["bytes"] for s in found["by_state"].values()))
        self.assertEqual(found["used_bytes"], sum(found["by_kind"].values()))
        self.assertEqual(list(found["by_kind"])[0], "original")


class Bill(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        import bill
        self.bill = bill

    def tearDown(self):
        self.stack.close()

    def test_daily_rows_are_the_tenant_records(self):
        tenants = [{"tenant_id": "t-b", "name": "B", "plan": "team", "quota_bytes": 100, "used_bytes": 150,
                    "usage_reported_at": 1780272000},
                   {"tenant_id": "t-a", "name": "A", "plan": "studio", "quota_bytes": 100}]
        rows = self.bill.daily_rows(tenants, "2026-06-01")
        self.assertEqual([r["tenant_id"] for r in rows], ["t-a", "t-b"])
        self.assertEqual((rows[1]["used_bytes"], rows[1]["over_quota_bytes"]), (150, 50))
        self.assertEqual((rows[0]["used_bytes"], rows[0]["over_quota_bytes"], rows[0]["usage_as_of"]), (0, 0, ""))
        self.assertEqual(rows[1]["usage_as_of"], "2026-06-01T00:00:00Z")
        self.assertEqual({r["usage_basis"] for r in rows}, {self.bill.BASIS})
        text = self.bill.to_csv(rows, self.bill.DAILY_COLUMNS)
        self.assertEqual(text.splitlines()[0], ",".join(self.bill.DAILY_COLUMNS))
        self.assertEqual(self.bill.from_csv(text)[1]["used_bytes"], "150")

    def test_a_month_is_its_days_added_up(self):
        def day(used, quota=100, plan="team"):
            return [{"tenant_id": "t-a", "name": "A", "plan": plan, "quota_bytes": str(quota), "used_bytes": str(used),
                     "over_quota_bytes": str(max(0, used - quota)), "usage_basis": "usage_report"}]
        rows = self.bill.monthly_rows("2026-06", {"2026-06-01": day(50), "2026-06-02": day(130),
                                                  "2026-06-03": day(90, quota=200, plan="studio")})
        (row,) = rows
        self.assertEqual((row["days"], row["average_used_bytes"], row["peak_used_bytes"], row["days_over_quota"]),
                         (3, 90, 130, 1))
        self.assertEqual((row["plan"], row["quota_bytes"]), ("studio", "200"))

    def test_names(self):
        import reports
        self.assertEqual(reports.usage_name("2026-06-01", "t-a"), "usage/2026-06-01/t-a.json")
        self.assertEqual(reports.daily_name("2026-06-01"), "billing/daily/2026-06-01.csv")
        self.assertEqual(reports.monthly_name("2026-06"), "billing/monthly/2026-06.csv")
        for bad in (lambda: reports.date("2026-13-01"), lambda: reports.date("yesterday"),
                    lambda: reports.month("2026-6"), lambda: reports.tenant("../t-a"), lambda: reports.month("2026-00")):
            with self.assertRaises(reports.BadName):
                bad()


class Actions(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant(used_bytes=5, usage_reported_at=1780000000)
        self.stack.tenant(env.OTHER)
        self.stack.store(env.asset(state="ready"), env.asset(state="failed", kinds=()),
                         env.asset(env.OTHER, state="ready"))

    def tearDown(self):
        self.stack.close()

    def test_one_tenants_report_and_recording_it(self):
        answer = self.stack.run(action="report", tenant_id=env.TENANT, date="2026-06-01")
        self.assertTrue(answer["ok"])
        report = answer["report"]
        self.assertFalse(report["recorded"])
        self.assertEqual(self.stack.stored_tenant()["used_bytes"], 5)
        self.assertIn(answer["object"], {k for _, k in self.stack.s3.objects})
        answer = self.stack.run(action="report", tenant_id=env.TENANT, date="2026-06-01", record=True)
        stored = self.stack.stored_tenant()
        self.assertEqual(stored["used_bytes"], answer["report"]["used_bytes"])
        self.assertEqual(stored["usage_reported_at"], answer["report"]["generated_at"])
        self.assertEqual(stored["plan"], "studio")                 # nothing else of the record changes
        self.assertEqual(self.stack.stored_tenant(env.OTHER)["used_bytes"], 0)

    def test_every_tenant_is_answered_with_counts_only(self):
        answer = self.stack.run(action="report", date="2026-06-01")
        self.assertEqual((answer["tenants"], answer["recorded"], answer["assets"]), (2, 0, 3))
        self.assertNotIn(env.TENANT, str(answer))
        self.assertEqual(self.stack.stored_tenant()["used_bytes"], 5)
        shown = self.stack.run(action="show", tenant_id=env.OTHER, date="2026-06-01")["report"]
        self.assertEqual(shown["tenant_id"], env.OTHER)

    def test_the_nightly_run_records_and_bills(self):
        answer = self.stack.run(action="nightly", date="2026-06-02")
        self.assertEqual((answer["ok"], answer["tenants"], answer["recorded"]), (True, 2, 2))
        report = self.stack.run(action="show", tenant_id=env.TENANT, date="2026-06-02")["report"]
        self.assertEqual(self.stack.stored_tenant()["used_bytes"], report["used_bytes"])
        import bill
        rows = bill.from_csv(self.stack.s3.text(answer["billing"]))
        mine = [r for r in rows if r["tenant_id"] == env.TENANT][0]
        self.assertEqual(int(mine["used_bytes"]), report["used_bytes"])
        runs = self.stack.run(action="runs")["runs"]
        self.assertEqual([r["date"] for r in runs], ["2026-06-02"])

    def test_billing_reads_the_tenant_record_not_the_records_of_assets(self):
        self.stack.tenant(used_bytes=424242)
        answer = self.stack.run(action="bill", date="2026-06-03")
        import bill
        rows = {r["tenant_id"]: r for r in bill.from_csv(self.stack.s3.text(answer["object"]))}
        self.assertEqual(rows[env.TENANT]["used_bytes"], "424242")

    def test_a_month_from_its_days(self):
        for day in ("2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-07-01"):
            self.stack.run(action="bill", date=day)
        answer = self.stack.run(action="bill", month="2026-06")
        self.assertEqual((answer["days"], answer["rows"]), (4, 2))
        self.assertFalse(self.stack.run(action="bill", month="2026-05")["ok"])

    def test_what_is_refused(self):
        for payload in ({"action": "report", "tenant_id": "t-devnobody"}, {"action": "show", "tenant_id": env.TENANT},
                        {"action": "show"}, {"action": "bill", "date": "2026-02-30"}, {"action": "runs", "limit": 0},
                        {"action": "everything"}, {}):
            self.assertFalse(self.stack.handler.handler(payload, None)["ok"], payload)


if __name__ == "__main__":
    unittest.main()
