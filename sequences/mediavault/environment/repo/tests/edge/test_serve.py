"""The edge answers what the delivery API answers, from its store when it may, and never keeps an
answer that a purge has overtaken."""

from __future__ import annotations

import contextlib
import io
import json
import time
import unittest

from tests.edge import edge_env
from tests.indexer import fakes, indexer_env


class EdgeCase(unittest.TestCase):
    def setUp(self):
        self.edge = edge_env.Edge()
        self.kind = sorted(k for k in self.edge.profiles.kinds())[0]

    def tearDown(self):
        self.edge.close()

    def ready_asset(self, **kwargs):
        record = indexer_env.asset(**kwargs)
        self.edge.store(record)
        return record


class MissThenHit(EdgeCase):
    def test_a_second_request_is_served_from_the_store(self):
        record = self.ready_asset()
        status, first, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, headers["X-Cache"]), (200, "Miss"))
        status, second, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, headers["X-Cache"]), (200, "Hit"))
        self.assertEqual(second["url"], first["url"])
        self.assertEqual(self.edge.origin_calls, 1)

    def test_the_answer_is_the_delivery_apis(self):
        record = self.ready_asset()
        _, body, _ = self.edge.get(record["asset_id"], self.kind)
        direct = self.edge.deliver.handler(indexer_env.request("GET", "/assets/{id}/renditions/{kind}",
                                                               params={"id": record["asset_id"], "kind": self.kind}), None)
        expected = json.loads(direct["body"])
        self.assertEqual(set(body), set(expected))
        self.assertEqual((body["content_type"], body["kind"], body["asset_id"]),
                         (expected["content_type"], expected["kind"], expected["asset_id"]))

    def test_a_hit_gives_the_links_remaining_validity(self):
        record = self.ready_asset()
        _, first, _ = self.edge.get(record["asset_id"], self.kind)
        entry = self.edge.cache.get(edge_env.TENANT, record["asset_id"], self.kind)
        self.edge.fake.dynamo.put_plain("edge_cache", dict(
            {k: v for k, v in entry.items() if k != "answer"}, stored_ms=entry["stored_ms"] - 50_000))
        _, second, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual(headers["X-Cache"], "Hit")
        self.assertEqual(int(headers["Age"]), 50)
        self.assertEqual(second["expires_in"], first["expires_in"] - 50)

    def test_an_entry_past_its_freshness_is_asked_for_again(self):
        record = self.ready_asset()
        self.edge.get(record["asset_id"], self.kind)
        entry = self.edge.cache.get(edge_env.TENANT, record["asset_id"], self.kind)
        self.edge.fake.dynamo.put_plain("edge_cache", dict(
            {k: v for k, v in entry.items() if k != "answer"}, fresh_until_ms=self.edge.cache.now_ms() - 1))
        _, _, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual(headers["X-Cache"], "Miss")
        self.assertEqual(self.edge.origin_calls, 2)

    def test_tenants_do_not_share_entries(self):
        record = self.ready_asset()
        self.edge.get(record["asset_id"], self.kind)
        status, body, headers = self.edge.get(record["asset_id"], self.kind, tenant=edge_env.OTHER)
        self.assertEqual((status, body["error"], headers["X-Cache"]), (404, "not_found", "Miss"))


class WhatIsKept(EdgeCase):
    def test_absent_files_are_kept_briefly(self):
        record = self.ready_asset(kinds=())
        status, body, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, body["error"]), (404, "rendition_not_found"))
        self.assertIn("max-age=30", headers["Cache-Control"])
        _, _, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual(headers["X-Cache"], "Hit")

    def test_an_asset_being_processed_is_not_kept(self):
        record = self.ready_asset(state="rendering", kinds=())
        for _ in range(2):
            status, body, headers = self.edge.get(record["asset_id"], self.kind)
            self.assertEqual((status, body["error"], headers["X-Cache"]), (409, "not_ready", "Miss"))
        self.assertEqual(self.edge.entries(), [])

    def test_a_request_that_could_not_name_an_entry_is_passed_through(self):
        status, body, headers = self.edge.get("ast-1", "Not-A-Kind")
        self.assertEqual((status, headers["X-Cache"]), (404, "Pass"))
        self.assertEqual(self.edge.entries(), [])

    def test_errors_of_the_origin_are_not_kept(self):
        self.edge.origin_answer = lambda event: {"statusCode": 503, "body": json.dumps({"error": "busy"})}
        record = self.ready_asset()
        for _ in range(2):
            status, _, headers = self.edge.get(record["asset_id"], self.kind)
            self.assertEqual((status, headers["X-Cache"]), (503, "Miss"))
        self.assertEqual(self.edge.entries(), [])


class Failures(EdgeCase):
    def test_an_origin_that_cannot_be_asked_is_a_502(self):
        def broken(event):
            raise RuntimeError("boom")
        self.edge.origin_answer = broken
        record = self.ready_asset()
        status, body, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, body["error"]), (502, "origin_unavailable"))
        self.assertEqual(headers["Cache-Control"], "private, no-store")

    def test_a_stale_entry_is_not_served_when_the_origin_fails(self):
        record = self.ready_asset()
        self.edge.get(record["asset_id"], self.kind)
        entry = self.edge.cache.get(edge_env.TENANT, record["asset_id"], self.kind)
        self.edge.fake.dynamo.put_plain("edge_cache", dict(
            {k: v for k, v in entry.items() if k != "answer"}, fresh_until_ms=self.edge.cache.now_ms() - 1))
        self.edge.origin_answer = lambda event: (_ for _ in ()).throw(RuntimeError("down"))
        status, body, _ = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual(status, 502)

    def test_a_store_that_fails_does_not_fail_the_answer(self):
        record = self.ready_asset()
        self.edge.fake.dynamo.fail_on["get_item:edge_cache"] = fakes.error("InternalServerError")
        self.edge.fake.dynamo.fail_on["transact_write_items"] = fakes.error("InternalServerError")
        with contextlib.redirect_stderr(io.StringIO()):
            status, body, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, headers["X-Cache"]), (200, "Miss"))
        self.assertNotIn("max-age", headers["Cache-Control"], "not kept, so not advertised as kept")

    def test_a_tenant_is_required(self):
        status, body, _ = indexer_env.call(self.edge.handler, "GET", "/assets/{id}/renditions/{kind}", tenant=None,
                                           params={"id": "ast-1", "kind": self.kind})
        self.assertEqual((status, body["error"]), (401, "tenant_required"))

    def test_unknown_route(self):
        status, body, _ = indexer_env.call(self.edge.handler, "POST", "/assets/{id}/renditions/{kind}",
                                           params={"id": "ast-1", "kind": self.kind})
        self.assertEqual((status, body["error"]), (404, "no_route"))


class Fences(EdgeCase):
    def test_an_answer_overtaken_by_a_purge_is_served_but_not_kept(self):
        record = self.ready_asset()

        def purge_while_in_flight(event):
            self.edge.cache.purge_asset(edge_env.TENANT, record["asset_id"], "test: changed meanwhile")
            return self.edge.deliver.handler(event, None)

        self.edge.origin_answer = purge_while_in_flight
        status, _, headers = self.edge.get(record["asset_id"], self.kind)
        self.assertEqual((status, headers["X-Cache"]), (200, "Miss"))
        self.assertEqual(self.edge.entries(), [])
        self.edge.origin_answer = None
        time.sleep(0.005)
        self.edge.get(record["asset_id"], self.kind)
        self.assertEqual(len(self.edge.entries()), 1, "a fill that starts after the purge is kept")

    def test_kind_tenant_and_everything_fences_also_hold_back_a_fill(self):
        record = self.ready_asset()
        for purge in (lambda: self.edge.cache.purge_kind(self.kind, "t"),
                      lambda: self.edge.cache.purge_tenant(edge_env.TENANT, "t"),
                      lambda: self.edge.cache.purge_everything("t")):
            def in_flight(event, purge=purge):
                purge()
                return self.edge.deliver.handler(event, None)
            self.edge.origin_answer = in_flight
            self.edge.get(record["asset_id"], self.kind)
            self.assertEqual(self.edge.entries(), [])


class Policy(EdgeCase):
    def test_keep_seconds(self):
        keep = self.edge.policy.keep_seconds
        self.assertEqual(keep(200, {"expires_in": 300}), self.edge.policy.TTL_SEC)
        self.assertEqual(keep(200, {"expires_in": 90}), 30)
        self.assertEqual(keep(200, {"expires_in": 61}), 0, "under the minimum")
        self.assertEqual(keep(200, {}), 0)
        self.assertEqual(keep(404, {"error": "unknown_kind"}), self.edge.policy.NEGATIVE_TTL_SEC)
        self.assertEqual(keep(404, {"error": "no_route"}), 0)
        self.assertEqual(keep(410, {"error": "gone"}), self.edge.policy.NEGATIVE_TTL_SEC)
        self.assertEqual(keep(409, {"error": "not_ready"}), 0)
        self.assertEqual(keep(500, {"error": "internal"}), 0)

    def test_aged_never_goes_below_zero_and_leaves_errors_alone(self):
        aged = self.edge.policy.aged
        self.assertEqual(aged(200, {"expires_in": 300, "url": "u"}, 20), {"expires_in": 280, "url": "u"})
        self.assertEqual(aged(200, {"expires_in": 10}, 20)["expires_in"], 0)
        self.assertEqual(aged(404, {"error": "not_found"}, 20), {"error": "not_found"})

    def test_an_answer_is_never_kept_past_its_links(self):
        for lifetime in range(0, 400, 7):
            seconds = self.edge.policy.keep_seconds(200, {"expires_in": lifetime})
            self.assertLessEqual(seconds, max(0, lifetime - self.edge.policy.LINK_MARGIN_SEC))


if __name__ == "__main__":
    unittest.main()
