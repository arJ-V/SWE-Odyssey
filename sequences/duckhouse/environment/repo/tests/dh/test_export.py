"""dh.export (ADR 0013): every refusal happens before a file is written, and a written file replaces the old
one whole."""

from __future__ import annotations

import csv
import unittest
from pathlib import Path

import duckdb

import _support as s

from dh import export


def nodes(**paths):
    return {f"model.duckhouse.{name}": {"original_file_path": path, "relation_name": f'"marts"."{name}"'}
            for name, path in paths.items()}


class SpecTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = self._tmp.__enter__()
        self._env = s.env(DH_LAKE_ROOT=self.root / "lake")
        self._env.__enter__()

    def tearDown(self):
        self._env.__exit__(None, None, None)
        self._tmp.__exit__(None, None, None)

    def refused(self, spec, text):
        with self.assertRaises(export.Refused) as caught:
            export.parts_of(Path("x.yml"), spec)
        self.assertIn(text, str(caught.exception))

    def test_one_model_spec(self):
        (part,) = export.parts_of(Path("x.yml"), {"name": "accounts", "model": "mart_x__accounts", "format": "jsonl",
                                                 "path": "crm/accounts.jsonl", "key": ["account_id"],
                                                 "columns": {"account_id": "varchar", "balance_usd": "decimal(18, 2)"}})
        self.assertEqual((part.label, part.fmt, part.key), ("accounts", "jsonl", ["account_id"]))
        self.assertEqual(part.types, {"account_id": "varchar", "balance_usd": "decimal(18,2)"})
        self.assertEqual(part.path, self.root / "lake" / "crm/accounts.jsonl")

    def test_sections_are_one_file_each(self):
        parts = export.parts_of(Path("x.yml"), {"name": "pack", "format": "csv", "path": "board/pack", "sections": [
            {"name": "a", "model": "m1", "columns": ["x"]}, {"name": "b", "model": "m2", "columns": ["y"]}]})
        self.assertEqual([p.label for p in parts], ["pack.a", "pack.b"])
        self.assertEqual(parts[1].path, self.root / "lake" / "board/pack/b.csv")

    def test_refusals(self):
        base = {"name": "e", "model": "m", "path": "p.csv", "columns": ["a"]}
        self.refused({**base, "name": "Bad-Name"}, "no valid name")
        self.refused({**base, "format": "xlsx"}, "format 'xlsx' is not one of")
        self.refused({**base, "path": ""}, "no path")
        self.refused({**base, "path": "../outside.csv"}, "leaves the lake")
        self.refused({**base, "sections": [{"name": "a", "model": "m"}]}, "either model or a list of sections")
        self.refused({**base, "key": ["b"]}, "b is not one of its columns")
        self.refused({**base, "format": "jsonl", "partition_by": ["a"]}, "partition_by is for csv and parquet")
        self.refused({**base, "exemption": {"reason": "none"}}, "an exemption names its ticket")
        self.refused({**base, "columns": []}, "columns must be a list of names or a mapping")
        self.refused({"name": "e", "path": "d", "sections": [{"name": "a", "model": "m", "columns": ["x"]},
                                                              {"name": "a", "model": "n", "columns": ["x"]}]},
                     "two sections share a name")


class CheckAndWriteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = self._tmp.__enter__()
        self._env = s.env(DH_LAKE_ROOT=self.root / "lake")
        self._env.__enter__()
        self.con = duckdb.connect()
        self.con.execute("create schema marts")
        self.con.execute("create table marts.mart_x__balances as select * from (values "
                         "('RB-100001', 10.50::decimal(18,2), date '2025-02-01'), "
                         "('RB-100002', 0.00::decimal(18,2), date '2025-03-01')) t(account_id, balance_usd, month)")
        self.con.execute("create table marts.legacy_thing as select 1 as a")
        self.nodes = nodes(mart_x__balances="models/marts/x/mart_x__balances.sql", legacy_thing="models/legacy/legacy_thing.sql")

    def tearDown(self):
        self.con.close()
        self._env.__exit__(None, None, None)
        self._tmp.__exit__(None, None, None)

    def part(self, **spec):
        base = {"name": "balances", "model": "mart_x__balances", "path": "x/balances.csv",
                "columns": {"account_id": "varchar", "balance_usd": "decimal(18,2)"}}
        (part,) = export.parts_of(Path("x.yml"), {**base, **spec})
        return part

    def check_refused(self, part, text):
        with self.assertRaises(export.Refused) as caught:
            export.check(part, self.nodes, self.con)
        self.assertIn(text, str(caught.exception))

    def test_check_refuses_what_the_contract_does_not_match(self):
        self.check_refused(self.part(model="mart_x__missing"), "no model mart_x__missing")
        self.check_refused(self.part(columns={"account_id": "varchar", "owner": "varchar"}), "has no column owner")
        self.check_refused(self.part(columns={"account_id": "varchar", "balance_usd": "double"}),
                           "balance_usd is decimal(18,2), the contract says double")
        self.check_refused(self.part(model="legacy_thing", columns=["a"]), "is not a mart or a metric (ADR 0013)")
        self.con.execute("insert into marts.mart_x__balances values ('RB-100001', 1.00, date '2025-04-01')")
        self.check_refused(self.part(key=["account_id"]), "1 value(s) of (account_id) on more than one row")

    def test_an_exemption_lets_a_legacy_model_out(self):
        part = self.part(model="legacy_thing", columns=["a"], exemption={"ticket": "DATA-1"})
        export.check(part, self.nodes, self.con)

    def test_write_replaces_the_file_whole(self):
        part = self.part()
        export.check(part, self.nodes, self.con)
        part.path.parent.mkdir(parents=True)
        part.path.write_text("old\n")
        self.assertEqual(export.write(part, self.con), 2)
        with part.path.open() as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(rows, [["account_id", "balance_usd"], ["RB-100001", "10.50"], ["RB-100002", "0.00"]])
        self.assertEqual(sorted(p.name for p in part.path.parent.iterdir()), ["balances.csv"])

    def test_partitioned_parquet_is_a_directory_per_value(self):
        part = self.part(format="parquet", path="x/balances", partition_by=["month"],
                         columns={"account_id": "varchar", "month": "date"})
        export.check(part, self.nodes, self.con)
        export.write(part, self.con)
        self.assertEqual(sorted(p.name for p in part.path.iterdir()), ["month=2025-02-01", "month=2025-03-01"])


if __name__ == "__main__":
    unittest.main()
