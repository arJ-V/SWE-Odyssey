"""Purges: on every change to an asset's record (the stream), and by hand. After each, the edge
answers what the delivery API answers now: a deleted asset, a retired kind and a new rendition
are not hidden behind what was kept before."""

from __future__ import annotations

import time
import unittest

from tests.edge import edge_env
from tests.indexer import fakes, indexer_env

T = edge_env.TENANT


class PurgeCase(unittest.TestCase):
    def setUp(self):
        self.edge = edge_env.Edge()
        self.kinds = self.edge.profiles.kinds()

    def tearDown(self):
        self.edge.close()

    def warmed(self, record, *kinds):
        self.edge.store(record)
        for kind in kinds or self.kinds:
            self.edge.get(record["asset_id"], kind, tenant=record["tenant_id"])
        return record


class OnChange(PurgeCase):
    def test_a_change_purges_every_entry_of_that_asset_and_no_other(self):
        changed, untouched = self.warmed(indexer_env.asset()), self.warmed(indexer_env.asset())
        answer = self.edge.changed(changed)
        self.assertEqual(answer, {"batchItemFailures": []})
        left = {(e["asset_id"], e["kind"]) for e in self.edge.entries()}
        self.assertFalse(any(asset == changed["asset_id"] for asset, _ in left))
        self.assertEqual({k for a, k in left if a == untouched["asset_id"]}, set(self.kinds))

    def test_changes_to_assets_the_edge_never_served_write_nothing(self):
        records = [indexer_env.asset() for _ in range(30)]
        self.edge.store(*records)
        answer = self.edge.changed(*records)
        self.assertEqual(answer, {"batchItemFailures": []})
        writes = [c for c in self.edge.fake.dynamo.calls if c[1] == "edge_cache" and c[0] != "query"]
        self.assertEqual(writes, [])
        self.assertEqual([c for c in self.edge.fake.dynamo.calls if c[1] == "edge_cache"], [("query", "edge_cache")],
                         "one read for the tenant")

    def test_a_fill_on_its_way_is_fenced_even_with_nothing_kept(self):
        record = indexer_env.asset()
        self.edge.store(record)
        started = self.edge.cache.now_ms() - 5
        self.edge.cache.mark_fill(T, record["asset_id"], started)
        self.edge.changed(record)
        kept = self.edge.cache.fill(T, record["asset_id"], self.kinds[0], status=200, answer={"expires_in": 300},
                                    started_ms=started, fresh_ms=60_000)
        self.assertFalse(kept, "the fill started before the change and must not be kept")


        record = self.warmed(indexer_env.asset(), self.kinds[0])
        deleted = dict(record, state="deleted", version=record["version"] + 1)
        self.edge.store(deleted)
        self.edge.changed(deleted)
        status, body, headers = self.edge.get(record["asset_id"], self.kinds[0])
        self.assertEqual(headers["X-Cache"], "Miss")
        self.assertNotEqual(status, 200)

    def test_a_removed_record_purges_too(self):
        record = self.warmed(indexer_env.asset(), self.kinds[0])
        self.edge.fake.dynamo.remove_plain("assets", T, record["asset_id"])
        self.edge.changed((T, record["asset_id"]), event="REMOVE")
        status, body, headers = self.edge.get(record["asset_id"], self.kinds[0])
        self.assertEqual((status, body["error"], headers["X-Cache"]), (404, "not_found", "Miss"))

    def test_a_rendition_added_replaces_a_kept_absence(self):
        field = self.edge.profiles.add("scrubbing")
        record = self.warmed(indexer_env.asset(kinds=()), "scrubbing")
        status, body, _ = self.edge.get(record["asset_id"], "scrubbing")
        self.assertEqual((status, body["error"]), (404, "rendition_not_found"))
        rendered = dict(record, **{field: "file/scrubbing"})
        self.edge.store(rendered)
        self.edge.changed(rendered)
        status, body, headers = self.edge.get(record["asset_id"], "scrubbing")
        self.assertEqual((status, headers["X-Cache"]), (200, "Miss"))

    def test_a_kind_taken_out_of_service_is_not_served_once_its_records_change(self):
        kind = self.kinds[0]
        field = self.edge.profiles.field(kind)
        record = self.warmed(indexer_env.asset(kinds=(kind,)), kind)
        self.edge.profiles.remove(kind)
        cleaned = {k: v for k, v in record.items() if k != field}
        self.edge.store(cleaned)
        _, _, headers = self.edge.get(record["asset_id"], kind)
        self.assertEqual(headers["X-Cache"], "Hit", "until the record changes the edge keeps what it had")
        self.edge.changed(cleaned)
        status, body, headers = self.edge.get(record["asset_id"], kind)
        self.assertEqual((status, body["error"], headers["X-Cache"]), (404, "unknown_kind", "Miss"))

    def test_a_failing_purge_is_retried_from_its_tenants_first_change(self):
        a, b = self.warmed(indexer_env.asset()), self.warmed(indexer_env.asset())
        self.edge.fake.dynamo.fail_on["batch_write_item:edge_cache"] = fakes.error("ProvisionedThroughputExceededException")
        event = indexer_env.stream_event(("MODIFY", a), ("MODIFY", b))
        answer = self.edge.handler.handler(event, None)
        self.assertEqual(answer["batchItemFailures"], [{"itemIdentifier": event["Records"][0]["dynamodb"]["SequenceNumber"]}])


class ByHand(PurgeCase):
    def test_a_reason_is_required(self):
        answer = self.edge.act("purge", tenant_id=T)
        self.assertEqual((answer["ok"], answer["error"]), (False, "reason_required"))

    def test_exactly_one_scope(self):
        for payload in ({}, {"tenant_id": T, "kind": "x"}, {"kind": "x", "everything": True}):
            answer = self.edge.act("purge", reason="r", **payload)
            self.assertEqual(answer["error"], "bad_request", payload)

    def test_purge_one_asset(self):
        a, b = self.warmed(indexer_env.asset()), self.warmed(indexer_env.asset())
        answer = self.edge.act("purge", tenant_id=T, asset_id=a["asset_id"], reason="customer replaced a file")
        self.assertEqual(answer["deleted"], len(self.kinds))
        self.assertEqual({e["asset_id"] for e in self.edge.entries()}, {b["asset_id"]})

    def test_purge_a_tenant(self):
        self.warmed(indexer_env.asset())
        other = self.warmed(indexer_env.asset(edge_env.OTHER))
        self.edge.act("purge", tenant_id=T, reason="offboarding")
        self.assertEqual({e["asset_id"] for e in self.edge.entries()}, {other["asset_id"]})

    def test_purge_a_kind_across_tenants(self):
        kind = self.kinds[0]
        self.warmed(indexer_env.asset())
        self.warmed(indexer_env.asset(edge_env.OTHER))
        answer = self.edge.act("purge", kind=kind, reason="kind retired")
        self.assertEqual(answer["deleted"], 2)
        self.assertNotIn(kind, {e["kind"] for e in self.edge.entries()})
        self.assertEqual(len(self.edge.entries()), 2 * (len(self.kinds) - 1))

    def test_a_kind_need_not_be_in_service_to_be_purged(self):
        answer = self.edge.act("purge", kind="nolonger_served", reason="kind retired")
        self.assertEqual((answer["ok"], answer["deleted"]), (True, 0))

    def test_purge_everything(self):
        self.warmed(indexer_env.asset())
        self.warmed(indexer_env.asset(edge_env.OTHER))
        self.edge.act("purge", everything=True, reason="edge misbehaving")
        self.assertEqual(self.edge.entries(), [])

    def test_inspect_shows_entries_and_fences_without_their_links(self):
        record = self.warmed(indexer_env.asset())
        self.edge.changed(record)
        time.sleep(0.005)          # a fill must start after the purge's moment to be kept
        self.edge.get(record["asset_id"], self.kinds[0])
        answer = self.edge.act("inspect", tenant_id=T, asset_id=record["asset_id"])
        self.assertEqual([e["kind"] for e in answer["entries"]], [self.kinds[0]])
        self.assertIn("asset", answer["fences_sec_ago"])
        self.assertNotIn("url", str(answer))

    def test_stats(self):
        self.warmed(indexer_env.asset())
        self.warmed(indexer_env.asset(kinds=()))
        answer = self.edge.act("stats", tenant_id=T)
        self.assertEqual(answer["assets"], 2)
        self.assertEqual(answer["fresh"], 2 * len(self.kinds))
        self.assertEqual(set(answer["by_status"]), {"200", "404"})

    def test_unknown_action_and_bad_ids(self):
        self.assertEqual(self.edge.act("flush")["error"], "unknown_action")
        self.assertEqual(self.edge.act("inspect", tenant_id="aurora", asset_id="ast-1")["error"], "bad_request")
        self.assertEqual(self.edge.act("inspect", tenant_id=T, asset_id="../x")["error"], "bad_request")


if __name__ == "__main__":
    unittest.main()
