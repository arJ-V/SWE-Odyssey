"""dh.graph: naming, layers, the walk, what hangs off a node, and when the manifest is stale."""

from __future__ import annotations

import os
import time
import unittest

import _support as s

from dh import graph as g


class GraphTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = s.scratch_repo(self._tmp.__enter__())
        self.gr = g.Graph(s.manifest(), self.root)

    def tearDown(self):
        self._tmp.__exit__(None, None, None)

    def uid(self, name):
        return self.gr.find(name)

    def test_layers_follow_adr_0001_paths(self):
        self.assertEqual(g.layer_of("models/staging/tallybird/stg_tallybird__invoices.sql"), "staging")
        self.assertEqual(g.layer_of("models/intermediate/int_revenue__lines.sql"), "intermediate")
        self.assertEqual(g.layer_of("models/marts/core/dim_accounts.sql"), "core")
        self.assertEqual(g.layer_of("models/marts/receivables/mart_receivables__ar_aging.sql"), "marts")
        self.assertEqual(g.layer_of("models/metrics/mtr_net_revenue.sql"), "metrics")
        self.assertIsNone(g.layer_of("models/finance/movements/mart_x.sql"))
        self.assertIsNone(g.layer_of("models/marts/product/mart_sales__x.sql"))
        self.assertEqual(g.area_of("models/marts/movements/mart_movements__mrr_basis.sql"), "movements")

    def test_find_by_name_source_path_and_unique_id(self):
        self.assertEqual(self.uid("int_revenue__lines"), "model.duckhouse.int_revenue__lines")
        self.assertEqual(self.uid("tallybird.invoices"), "source.duckhouse.tallybird.invoices")
        self.assertEqual(self.uid("models/intermediate/int_revenue__close.sql"), "model.duckhouse.int_revenue__close")
        self.assertEqual(self.uid("int_revenue__close.sql"), "model.duckhouse.int_revenue__close")
        self.assertEqual(self.uid("exposure.duckhouse.growth_board"), "exposure.duckhouse.growth_board")

    def test_an_unknown_name_suggests_near_ones(self):
        with self.assertRaises(g.Missing) as caught:
            self.gr.find("revenue_lines")
        self.assertIn("int_revenue__lines", str(caught.exception))

    def test_walk_down_reaches_each_node_once_at_its_shortest_distance(self):
        walked = self.gr.walk(self.uid("int_revenue__lines"), down=True)
        names = [(d, self.gr.name(u)) for d, u, _ in walked]
        self.assertEqual(names[0], (1, "mart_finance__revenue_monthly"))
        self.assertIn((2, "mart_movements__logo_months"), names)
        self.assertIn((3, "mart_movements__churned_accounts"), names)
        self.assertIn((3, "growth_board"), names)
        self.assertEqual(len(names), len({n for _, n in names}))

    def test_walk_respects_depth_and_leaves_tests_out(self):
        walked = self.gr.walk(self.uid("mart_finance__revenue_monthly"), down=True, depth=1)
        self.assertEqual([self.gr.name(u) for _, u, _ in walked], ["mart_movements__logo_months"])
        up = self.gr.walk(self.uid("mart_finance__revenue_monthly"), down=False)
        self.assertEqual(sorted(self.gr.name(u) for _, u, _ in up),
                         ["int_revenue__close", "int_revenue__lines", "stg_tallybird__invoices", "tallybird.invoices"])

    def test_tests_and_unit_tests_of_a_model(self):
        fin = self.uid("mart_finance__revenue_monthly")
        kinds = sorted(self.gr.test_name(t) for t in self.gr.tests_of(fin))
        self.assertEqual(kinds, ["dh_close_reconciles", "dh_grain", "not_null"])
        self.assertEqual([self.gr.name(u) for u in self.gr.unit_tests_of(fin)], ["serves_signed"])
        logos = self.uid("mart_movements__logo_months")
        self.assertEqual([self.gr.test_name(t) for t in self.gr.tests_of(logos)], ["singular"])

    def test_exports_are_read_from_the_specs_sections(self):
        uses = self.gr.exports()
        self.assertEqual([(u.label, u.model) for u in uses],
                         [("growth_pack.logos", "mart_movements__logo_months"),
                          ("growth_pack.revenue", "mart_finance__revenue_monthly")])
        self.assertEqual(uses[0].columns, ("account_id", "paying"))
        self.assertEqual(uses[1].spec, "exports/growth_pack.yml")

    def test_mentions_skip_comments_and_partial_words(self):
        logos = self.uid("mart_movements__logo_months")
        self.assertEqual(self.gr.mentions(logos, "status"), [3])
        self.assertEqual(self.gr.mentions(logos, "stat"), [])

    def test_where_names_the_mart_area(self):
        self.assertEqual(self.gr.where(self.uid("mart_movements__logo_months")), "marts/movements")
        self.assertEqual(self.gr.where(self.uid("tallybird.invoices")), "source")


class StaleTest(unittest.TestCase):
    def test_a_newer_model_file_makes_the_manifest_stale(self):
        with s.tmpdir() as root:
            manifest = s.write(root, ".dh/target/manifest.json", "{}")
            sql = s.write(root, "models/intermediate/int_a__b.sql", "select 1")
            old = time.time() - 100
            os.utime(sql, (old, old))
            self.assertFalse(g.stale(manifest, root))
            os.utime(sql, None)
            os.utime(manifest, (old - 10, old - 10))
            self.assertTrue(g.stale(manifest, root))
            self.assertTrue(g.stale(root / "nope.json", root))

    def test_load_without_parse_reads_the_manifest_under_dh_work(self):
        with s.tmpdir() as root:
            s.scratch_repo(root)
            with s.env(DH_WORK=str(root / ".dh")):
                gr = g.load(parse=False, repo=root)
            self.assertIn("model.duckhouse.int_revenue__lines", gr.nodes)

    def test_load_without_a_manifest_says_how_to_get_one(self):
        with s.tmpdir() as root, s.env(DH_WORK=str(root / ".dh")):
            with self.assertRaises(g.Missing) as caught:
                g.load(parse=False, repo=root)
            self.assertIn("bin/dh build", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
