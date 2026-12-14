"""mv-indexer's operator actions: stats, check, reindex; one tenant per call."""

from __future__ import annotations

import sys
import unittest

from tests.indexer import indexer_env

T = indexer_env.TENANT


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.fake = indexer_env.install()
        self.handler = indexer_env.load("indexer")
        self.indexing = sys.modules["indexing"]
        self.maintenance = sys.modules["maintenance"]

    def tearDown(self):
        indexer_env.unload("indexer")
        indexer_env.uninstall()

    def act(self, action, **payload):
        return self.handler.handler(dict(payload, action=action), None)

    def library(self, count=3, **kwargs):
        records = [indexer_env.asset(name=f"reel-{n}.mov", **kwargs) for n in range(count)]
        indexer_env.put_assets(self.fake, *records)
        return records

    def test_every_action_needs_one_tenant(self):
        for action in ("stats", "check", "reindex"):
            answer = self.act(action)
            self.assertEqual((answer["ok"], answer["error"]), (False, "bad_request"), action)

    def test_unknown_action(self):
        answer = self.act("rebuild-everything")
        self.assertEqual((answer["ok"], answer["error"]), (False, "unknown_action"))

    def test_reindex_walks_the_tenant_and_check_then_agrees(self):
        records = self.library(4)
        before = self.act("check", tenant_id=T)
        self.assertEqual(before["missing"], 4)
        self.assertEqual(sorted(before["missing_ids"]), sorted(r["asset_id"] for r in records))
        answer = self.act("reindex", tenant_id=T)
        self.assertEqual(answer["outcomes"], {"indexed": 4})
        self.assertIsNone(answer["next"])
        after = self.act("check", tenant_id=T)
        self.assertEqual((after["missing"], after["extra"], after["stale"], after["gone"]), (0, 0, 0, []))

    def test_reindex_continues_from_its_cursor_when_out_of_time(self):
        self.library(5)
        self.maintenance.PAGE = 2
        self.maintenance.BUDGET_SEC = -1
        answer = self.act("reindex", tenant_id=T)
        self.assertEqual(sum(answer["outcomes"].values()), 2)
        total = 2
        while answer["next"]:
            answer = self.act("reindex", tenant_id=T, cursor=answer["next"])
            total += sum(answer["outcomes"].values())
        self.assertEqual(total, 5)

    def test_check_finds_stale_extra_and_gone_documents(self):
        stale, extra, gone = self.library(3)
        self.act("reindex", tenant_id=T)
        indexer_env.put_assets(self.fake, dict(stale, state="rendering", version=stale["version"] + 1),
                               dict(extra, state="deleted", version=extra["version"] + 1))
        self.fake.dynamo.remove_plain("assets", T, gone["asset_id"])
        answer = self.act("check", tenant_id=T)
        self.assertEqual(answer["stale_ids"], [stale["asset_id"]])
        self.assertEqual(answer["extra_ids"], [extra["asset_id"]])
        self.assertEqual(answer["gone"], [gone["asset_id"]])
        repaired = [self.act("reindex", tenant_id=T, asset_id=r["asset_id"])["outcome"] for r in (stale, extra, gone)]
        self.assertEqual(repaired, ["updated", "removed", "removed"])

    def test_stats_counts_documents_terms_and_truncation(self):
        self.library(2)
        big = indexer_env.asset(name="big.mov", metadata={"notes": " ".join(f"w{i}" for i in range(1000))})
        indexer_env.put_assets(self.fake, big)
        self.act("reindex", tenant_id=T)
        answer = self.act("stats", tenant_id=T)
        self.assertEqual(answer["documents"], 3)
        self.assertEqual(answer["truncated"], 1)
        terms = sum(len(i["terms"]) for i in self.fake.dynamo.plain("search_index"))
        self.assertEqual(answer["terms"], terms)
        self.assertTrue(answer["searchable_in_full"])

    def test_a_cursor_from_elsewhere_is_refused(self):
        self.assertEqual(self.act("check", tenant_id=T, cursor="%%%")["error"], "bad_cursor")
        self.assertEqual(self.act("reindex", tenant_id=T, cursor="[1]")["error"], "bad_cursor")

    def test_nothing_here_writes_the_catalog(self):
        self.library(2)
        self.act("reindex", tenant_id=T)
        self.act("check", tenant_id=T)
        self.act("stats", tenant_id=T)
        writes = [c for c in self.fake.dynamo.calls if c[1] == "assets" and c[0] not in ("get_item", "batch_get_item", "query")]
        self.assertEqual(writes, [])


if __name__ == "__main__":
    unittest.main()
