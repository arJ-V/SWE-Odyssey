"""dh audit and the house tests' report (dh.report) over a scratch warehouse holding stored failures."""

from __future__ import annotations

import json
import unittest

import duckdb

import _support as s

from dh import audit, report
from dh import graph as g


def warehouse(path):
    con = duckdb.connect(str(path))
    con.execute("create schema audit")
    con.execute("create table audit.dh_grain_fin as select date '2025-02-01' as month, 'RB-100001' as account_id, 2 as n_rows")
    con.execute("create table audit.not_null_fin_month as select null::date as month where false")
    con.execute("create table audit.dh_close_reconciles_fin as select 'RB-100002' as account_id, 10.00 as computed, "
                "9.00 as signed, 9.00 as served, 0.50 as booked "
                "union all select 'RB-100001', 5.00, 5.00, 4.00, 0.00")
    con.execute("create table audit.old_test_nobody_runs as select 1 as x")
    con.close()


class AuditTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = s.scratch_repo(self._tmp.__enter__())
        warehouse(self.root / "w.duckdb")
        s.write(self.root, ".dh/target/run_results.json", json.dumps({"results": [
            {"unique_id": "test.duckhouse.dh_grain_fin", "status": "fail"},
            {"unique_id": "test.duckhouse.not_null_fin_month", "status": "pass"}]}))
        self._env = s.env(DH_WAREHOUSE=self.root / "w.duckdb", DH_WORK=self.root / ".dh")
        self._env.__enter__()
        self.gr = g.Graph(s.manifest(), self.root)

    def tearDown(self):
        self._env.__exit__(None, None, None)
        self._tmp.__exit__(None, None, None)

    def items(self):
        con = duckdb.connect(str(self.root / "w.duckdb"), read_only=True)
        try:
            return con, audit.stored(con, self.gr)
        except Exception:
            con.close()
            raise

    def test_stored_relations_are_matched_to_their_tests(self):
        con, items = self.items()
        con.close()
        by = {i.relation: i for i in items}
        self.assertEqual((by["dh_grain_fin"].kind, by["dh_grain_fin"].model, by["dh_grain_fin"].rows, by["dh_grain_fin"].last),
                         ("dh_grain", "mart_finance__revenue_monthly", 1, "fail"))
        self.assertEqual((by["not_null_fin_month"].rows, by["not_null_fin_month"].last), (0, "pass"))
        self.assertEqual(by["dh_close_reconciles_fin"].last, "-")
        self.assertEqual(by["old_test_nobody_runs"].kind, "stale")

    def test_summary_lists_failing_tests_and_exits_1(self):
        con, items = self.items()
        try:
            with s.captured() as out:
                code = audit.report(con, self.gr, items, None, False, 20)
        finally:
            con.close()
        self.assertEqual(code, 1)
        self.assertIn("4 relation(s); 2 test(s) holding failing rows; 1 stale", out[0])
        self.assertIn("dh_close_reconciles on mart_finance__revenue_monthly", out[0])
        self.assertNotIn("not_null_fin_month", out[0])

    def test_all_shows_empty_and_stale_relations(self):
        con, items = self.items()
        try:
            with s.captured() as out:
                audit.report(con, self.gr, items, None, True, 20)
        finally:
            con.close()
        self.assertIn("not_null_fin_month", out[0])
        self.assertIn("old_test_nobody_runs", out[0])

    def test_a_name_prints_the_stored_rows(self):
        con, items = self.items()
        try:
            with s.captured() as out:
                code = audit.report(con, self.gr, items, "dh_close", False, 1)
        finally:
            con.close()
        self.assertEqual(code, 0)
        self.assertIn("account_id | computed | signed | served | booked", out[0])
        self.assertIn("... 1 more (-n)", out[0])

    def test_no_warehouse(self):
        with s.env(DH_WAREHOUSE=self.root / "none.duckdb"), s.captured() as out:
            self.assertEqual(audit.run(None, False, 20, parse=False), 1)
        self.assertIn("no warehouse", out[0])


class ReportTest(unittest.TestCase):
    def test_lines_per_house_rule(self):
        grain = report._line("H3-grain", "m", [{"month": "2025-02-01", "account_id": "RB-1", "n_rows": 2},
                                               {"month": "2025-01-01", "account_id": "RB-2", "n_rows": 3}])
        self.assertEqual(grain, "FAIL H3-grain m: 5 rows share a grain key, first (2025-01-01, RB-2)")
        history = report._line("H3-history", "h", [{"period_key": "RB-1", "valid_from": "2025-01-02"}])
        self.assertEqual(history, "FAIL H3-history h: 1 overlapping periods, first RB-1 at 2025-01-02")
        close = report._line("H5-close", "f", [{"account_id": "RB-2", "computed": 10, "signed": 9, "served": 9, "booked": 0.5},
                                               {"account_id": "RB-1", "computed": 5, "signed": 5, "served": 4, "booked": 0}])
        self.assertEqual(close, "FAIL H5-close f RB-1: closed months computed 5.00, signed 5.00, served 4.00, "
                                "adjustment booked 0.00 (1 more account(s))")

    def test_house_failures_read_the_last_run(self):
        with s.tmpdir() as root:
            warehouse(root / "w.duckdb")
            manifest = s.manifest()
            for node in manifest["nodes"].values():
                if node["resource_type"] == "test":
                    node["relation_name"] = f'"audit"."{node["alias"]}"'
            s.write(root, ".dh/target/manifest.json", json.dumps(manifest))
            s.write(root, ".dh/target/run_results.json", json.dumps({"results": [
                {"unique_id": "test.duckhouse.dh_grain_fin", "status": "fail"},
                {"unique_id": "test.duckhouse.not_null_fin_month", "status": "fail"},
                {"unique_id": "test.duckhouse.dh_close_reconciles_fin", "status": "pass"}]}))
            with s.env(DH_WAREHOUSE=root / "w.duckdb", DH_WORK=root / ".dh"):
                lines = report.house_failures()
        self.assertEqual(lines, ["FAIL H3-grain mart_finance__revenue_monthly: 2 rows share a grain key, first (2025-02-01, RB-100001)"])

    def test_no_run_results_no_lines(self):
        with s.tmpdir() as root, s.env(DH_WORK=root / ".dh"):
            self.assertEqual(report.house_failures(), [])


if __name__ == "__main__":
    unittest.main()
