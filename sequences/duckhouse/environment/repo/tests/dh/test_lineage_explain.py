"""dh lineage and dh explain over a hand-written manifest: what they print and what they leave out."""

from __future__ import annotations

import unittest

import _support as s

from dh import explain, lineage
from dh import graph as g


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = s.scratch_repo(self._tmp.__enter__())
        self.gr = g.Graph(s.manifest(), self.root)

    def tearDown(self):
        self._tmp.__exit__(None, None, None)

    def lineage(self, name, up=False, down=False, depth=None, column=None, paths=False):
        with s.captured() as out:
            code = lineage.show(self.gr, self.gr.find(name), up, down, depth, column, paths)
        self.assertEqual(code, 0)
        return out[0]

    def explain(self, name, sql=False):
        with s.captured() as out:
            code = explain.show(self.gr, name, sql)
        return code, out[0]


class LineageTest(Base):
    def test_default_is_one_level_up_and_every_level_down(self):
        text = self.lineage("mart_finance__revenue_monthly")
        reads = text.split("read by")[0]
        self.assertIn("int_revenue__lines", reads)
        self.assertNotIn("stg_tallybird__invoices", reads)
        below = text.split("read by")[1]
        self.assertIn("mart_movements__logo_months", below)
        self.assertIn("mart_movements__churned_accounts", below)
        self.assertIn("(via mart_movements__logo_months)", below)

    def test_exposures_exports_and_tests_are_listed(self):
        text = self.lineage("mart_finance__revenue_monthly")
        self.assertIn("growth_board", text)
        self.assertIn("growth_pack.revenue", text)
        self.assertIn("growth_pack.logos", text)
        self.assertIn("3 model(s): 4 data test(s), 1 unit test(s)", text)

    def test_up_walks_to_the_source(self):
        text = self.lineage("mart_finance__revenue_monthly", up=True)
        self.assertIn("tallybird.invoices", text)
        self.assertNotIn("read by", text)

    def test_column_follows_only_readers_that_name_it(self):
        text = self.lineage("dim_accounts__history", column="status")
        self.assertIn("mart_movements__logo_months", text)
        self.assertIn("models/marts/movements/mart_movements__logo_months.sql:3", text)
        self.assertNotIn("mart_movements__churned_accounts", text)

    def test_column_nobody_reads_says_so(self):
        text = self.lineage("dim_accounts__history", column="segment")
        self.assertIn("no model below it names the column", text)

    def test_paths_prints_each_file_once(self):
        text = self.lineage("int_revenue__lines", down=True, paths=True)
        lines = text.split()
        self.assertEqual(lines[0], "models/intermediate/int_revenue__lines.sql")
        self.assertIn("exports/growth_pack.yml", lines)
        self.assertEqual(len(lines), len(set(lines)))


class ExplainTest(Base):
    def test_model_page(self):
        code, text = self.explain("mart_finance__revenue_monthly")
        self.assertEqual(code, 0)
        self.assertIn("grain       [month, account_id]; dh_grain tested", text)
        self.assertIn("contract    enforced", text)
        self.assertIn("(YAML: models/marts/finance/_finance__models.yml)", text)
        self.assertIn("growth_pack.revenue (exports/growth_pack.yml)", text)
        self.assertIn("close:      reads int_revenue__close; reconciled here", text)
        self.assertIn("unit serves_signed", text)
        self.assertIn("H4-metric mart_finance__revenue_monthly.net_revenue_usd: DATA-1", text)

    def test_only_adrs_the_repository_has_are_cited(self):
        _, text = self.explain("mart_finance__revenue_monthly")
        rules = text.split("house rules:")[1]
        self.assertIn("ADR 0001: Layers and naming", rules)
        self.assertIn("ADR 0005: Month-end close", rules)
        self.assertNotIn("0003", rules)

    def test_adrs_by_kind(self):
        fin = self.gr.find("mart_finance__revenue_monthly")
        self.assertEqual(explain.adrs_for(self.gr, fin), ["0001", "0003", "0004", "0005", "0013", "0014"])
        hist = self.gr.find("dim_accounts__history")
        self.assertIn("0006", explain.adrs_for(self.gr, hist))
        self.assertIn("0010", explain.adrs_for(self.gr, self.gr.find("mart_movements__logo_months")))
        self.assertEqual(explain.adrs_for(self.gr, self.gr.find("tallybird.invoices")), ["0002"])

    def test_source_page_lists_kinds_and_clocks(self):
        code, text = self.explain("tallybird.invoices")
        self.assertEqual(code, 0)
        self.assertIn("kind vendor_ts; clock tallybird_local", text)
        self.assertIn("read by:    stg_tallybird__invoices", text)

    def test_export_page_when_no_node_has_the_name(self):
        code, text = self.explain("growth_pack")
        self.assertEqual(code, 0)
        self.assertIn("growth_pack.logos: mart_movements__logo_months (marts/movements)", text)
        self.assertIn("columns account_id, paying", text)

    def test_export_by_its_file(self):
        code, text = self.explain("exports/growth_pack.yml")
        self.assertEqual(code, 0)
        self.assertIn("export growth_pack", text)
        code, text = self.explain("exports/nothing.yml")
        self.assertEqual(code, 1)

    def test_unknown_name(self):
        code, text = self.explain("no_such_thing")
        self.assertEqual(code, 1)
        self.assertIn("no model, seed, source or exposure named 'no_such_thing'", text)


if __name__ == "__main__":
    unittest.main()
