"""The release runner's rules (ADR 0008) and the ledger, on a scratch warehouse: what is skipped, what is
refused, and what an applied step records. dh/release.py and dh/ledger.py are tested, never changed here."""

from __future__ import annotations

import unittest

import duckdb

import _support as s

from dh import ledger, release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = self._tmp.__enter__()
        self.steps = self.root / "releases"
        self._env = s.env(DH_WAREHOUSE=self.root / "w.duckdb", DH_RUN_TIME="2025-03-01T02:00:00Z")
        self._env.__enter__()

    def tearDown(self):
        self._env.__exit__(None, None, None)
        self._tmp.__exit__(None, None, None)

    def step(self, name, text):
        return s.write(self.root, f"releases/{name}", text)

    def apply_all(self):
        run = ledger.Run("deploy")
        pending = release.plan(release.steps(self.steps))
        with s.captured() as self.printed:
            done = release.run_phase(pending, "pre", run) + release.run_phase(pending, "post", run)
        run.finish(True, "test")
        return done

    def test_names_and_phases(self):
        self.step("0003_fix.sql", "-- phase: post\nselect 1;\n")
        self.step("0004_drop_old.yml", "op: drop\nrelation: legacy.old\n")
        self.step("0005_rederive.yml", "op: backfill\nfact: fct_x\n")
        found = release.steps(self.steps)
        self.assertEqual([(x.number, x.phase) for x in found], [(3, "post"), (4, "pre"), (5, "post")])

    def test_bad_names_ops_and_duplicate_numbers_are_refused(self):
        with self.assertRaises(release.Refused):
            release.load(s.write(self.root, "elsewhere/12_fix.sql", "select 1;"))
        with self.assertRaises(release.Refused):
            release.load(s.write(self.root, "elsewhere/0012_x.yml", "op: rewrite_everything\n"))
        self.step("0013_a.sql", "select 1;")
        self.step("0013_b.sql", "select 2;")
        with self.assertRaises(release.Refused) as caught:
            release.steps(self.steps)
        self.assertIn("two steps numbered 0013", str(caught.exception))

    def test_a_step_applies_once_and_is_recorded(self):
        self.step("0001_make.sql", "create schema if not exists marts; create table marts.t as select 1 as a;")
        self.assertEqual(self.apply_all(), ["0001_make.sql"])
        self.assertEqual(self.apply_all(), [])
        (name, sha, phase, at), = ledger.applied().values()
        self.assertEqual((name, phase, str(at)), ("0001_make.sql", "pre", "2025-03-01 02:00:00"))
        self.assertEqual(len(sha), 64)
        runs = ledger.runs()
        self.assertEqual([(r[1], r[4]) for r in runs], [("deploy", "success"), ("deploy", "success")])

    def test_a_changed_applied_step_is_refused(self):
        path = self.step("0001_make.sql", "create table t as select 1 as a;")
        self.apply_all()
        path.write_text("create table t as select 2 as a;")
        with self.assertRaises(release.Refused) as caught:
            release.plan(release.steps(self.steps))
        self.assertIn("an applied step never changes", str(caught.exception))

    def test_numbers_only_go_up(self):
        self.step("0002_second.sql", "create table t2 as select 1 as a;")
        self.apply_all()
        self.step("0001_late.sql", "select 1;")
        with self.assertRaises(release.Refused) as caught:
            release.plan(release.steps(self.steps))
        self.assertIn("numbers are never reused", str(caught.exception))

    def test_a_failing_step_leaves_no_trace(self):
        self.step("0001_bad.sql", "create table t as select 1 as a; select * from no_such_table;")
        with self.assertRaises(duckdb.Error):
            self.apply_all()
        self.assertEqual(ledger.applied(), {})
        con = duckdb.connect(str(self.root / "w.duckdb"), read_only=True)
        try:
            tables = con.execute("select table_name from information_schema.tables where table_schema = 'main'").fetchall()
        finally:
            con.close()
        self.assertEqual(tables, [])

    def test_drop_step(self):
        con = duckdb.connect(str(self.root / "w.duckdb"))
        con.execute("create schema legacy; create table legacy.old as select 1 as a")
        con.close()
        self.step("0001_drop_old.yml", "op: drop\nrelation: legacy.old\n")
        self.step("0002_drop_gone.yml", "op: drop\nrelation: legacy.gone\n")
        self.apply_all()
        self.assertIn("dropped legacy.old", self.printed[0])
        self.assertIn("legacy.gone did not exist", self.printed[0])
        self.assertEqual(sorted(ledger.applied()), [1, 2])


if __name__ == "__main__":
    unittest.main()
