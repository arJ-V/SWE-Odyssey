"""dh test: the selection it hands dbt, how changed files map to models, and its failure summary. dbt itself
is replaced by a recorder: nothing is built."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from unittest import mock

import _support as s

from dh import graph as g
from dh import testrun


class SelectionTest(unittest.TestCase):
    def test_selection(self):
        self.assertEqual(testrun.selection([], False, False, False), [])
        self.assertEqual(testrun.selection([], False, True, False), ["--select", "test_type:unit"])
        self.assertEqual(testrun.selection(["a", "b"], False, False, True), ["--select", "a,test_type:data", "b,test_type:data"])
        self.assertEqual(testrun.selection(["a"], True, False, False), ["--select", "a+1"])

    def test_yaml_names(self):
        with s.tmpdir() as root:
            path = s.write(root, "models/x/_x.yml", """
                models:
                  - name: mart_x__one
                unit_tests:
                  - name: t
                    model: mart_x__two
                sources:
                  - name: vendor
                    tables:
                      - name: feed
                """)
            self.assertEqual(testrun.yaml_names(path), {"mart_x__one", "mart_x__two", "vendor.feed"})
            self.assertEqual(testrun.yaml_names(root / "missing.yml"), set())


class ChangedTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = s.scratch_repo(self._tmp.__enter__())
        s.write(self.root, "models/marts/finance/_finance__models.yml", "models:\n  - name: mart_finance__revenue_monthly\n")
        s.write(self.root, "models/staging/tallybird/_tallybird__sources.yml",
                "sources:\n  - name: tallybird\n    tables:\n      - name: invoices\n")
        self.gr = g.Graph(s.manifest(), self.root)

    def tearDown(self):
        self._tmp.__exit__(None, None, None)

    def test_files_map_to_models(self):
        found, unmapped = testrun.models_for(self.gr, [
            "models/intermediate/int_revenue__close.sql",
            "models/marts/finance/_finance__models.yml",
            "models/staging/tallybird/_tallybird__sources.yml",
            "macros/dh_minor_to_usd.sql",
            "seeds/fx_monthly.csv",
            "tests/movements/assert_logos_balance.sql",
            "docs/adr/0005-month-end-close.md",
        ])
        self.assertEqual(found, ["fx_monthly", "int_revenue__close", "int_revenue__lines", "mart_finance__revenue_monthly",
                                 "stg_tallybird__invoices"])
        self.assertEqual(unmapped, ["tests/movements/assert_logos_balance.sql"])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_changed_files_come_from_git(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        git("init", "-q")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
        s.write(self.root, "models/intermediate/int_revenue__close.sql", "select 2")
        s.write(self.root, "exports/growth_pack.yml", "name: growth_pack\n")
        self.assertEqual(testrun.changed_files(self.root),
                         ["exports/growth_pack.yml", "models/intermediate/int_revenue__close.sql"])

    def test_changed_outside_git_is_refused(self):
        with s.tmpdir() as bare, s.env(GIT_CEILING_DIRECTORIES=str(bare.parent)):
            with self.assertRaises(g.Missing):
                testrun.changed_files(bare)


class MainTest(unittest.TestCase):
    def run_main(self, argv, results=None):
        calls = []
        with s.tmpdir() as root, s.env(DH_WORK=root / ".dh"):
            if results is not None:
                s.write(root, ".dh/target/run_results.json", json.dumps({"results": results}))
            with mock.patch.object(testrun, "dbt", side_effect=lambda *a, **k: calls.append(a) or 0), \
                    mock.patch.object(testrun.report, "house_failures", return_value=[]), s.captured() as out:
                code = testrun.main(argv)
        return code, calls, out[0]

    def test_unit_tests_of_two_models(self):
        code, calls, _ = self.run_main(["--unit", "--model", "b", "a"])
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("test", "--select", "a,test_type:unit", "b,test_type:unit")])

    def test_dbt_arguments_pass_through(self):
        _, calls, _ = self.run_main(["--data", "--", "--threads", "1"])
        self.assertEqual(calls, [("test", "--select", "test_type:data", "--threads", "1")])

    def test_list_runs_dbt_ls(self):
        _, calls, _ = self.run_main(["--list", "--model", "a", "--children"])
        self.assertEqual(calls, [("ls", "--resource-type", "test", "--resource-type", "unit_test", "--select", "a+1")])

    def test_failing_unit_tests_are_summarized(self):
        results = [{"unique_id": "unit_test.duckhouse.int_revenue__lines.lines_convert", "status": "fail",
                    "message": "actual differs from expected:\n@@ ,amount_usd"},
                   {"unique_id": "unit_test.duckhouse.dim_accounts.regions", "status": "pass"}]
        _, _, out = self.run_main([], results)
        self.assertIn("FAIL unit int_revenue__lines::lines_convert: actual differs from expected:", out)
        self.assertNotIn("regions", out)


if __name__ == "__main__":
    unittest.main()
