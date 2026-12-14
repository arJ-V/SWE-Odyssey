"""Changes to assets become events: once per asset for `asset.ready`, never for changes that are not
changes of state, nothing at all for tenants without endpoints (docs/adr/0019-webhooks.md)."""

from __future__ import annotations

import json
import unittest

from tests.webhooks import webhooks_env as env

T0 = env.EPOCH


class Decide(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        import decide
        import events
        self.decide, self.events = decide, events

    def tearDown(self):
        self.stack.close()

    def history(self, *types):
        return [{"type": t, "event_id": f"evt_{i}"} for i, t in enumerate(types)]

    def test_fresh_means_the_state_changed_during_the_changes(self):
        self.assertTrue(self.decide.fresh({"updated_at": T0}, T0))
        self.assertTrue(self.decide.fresh({"updated_at": T0 - 2}, T0 + 0.9))     # whole seconds
        self.assertFalse(self.decide.fresh({"updated_at": T0 - 60}, T0))
        self.assertFalse(self.decide.fresh({}, T0))
        self.assertFalse(self.decide.fresh(None, T0))

    def test_the_rules(self):
        e, a = self.events, self.decide.announcement
        self.assertEqual(a({"state": "ready"}, [], True), e.READY)
        self.assertEqual(a({"state": "partial"}, [], True), e.READY)
        self.assertIsNone(a({"state": "ready"}, self.history(e.READY), True))
        self.assertIsNone(a({"state": "ready"}, self.history(e.READY, e.FAILED), True))
        self.assertEqual(a({"state": "ready"}, self.history(e.FAILED), True), e.READY)
        self.assertEqual(a({"state": "failed"}, self.history(e.FAILED), True), e.FAILED)
        self.assertEqual(a({"state": "deleted"}, self.history(e.READY), True), e.DELETED)
        self.assertIsNone(a({"state": "deleted"}, self.history(e.READY, e.DELETED), True))
        self.assertEqual(a({"state": "ready"}, self.history(e.READY, e.DELETED), True), e.RESTORED)
        self.assertEqual(a({"state": "failed"}, self.history(e.FAILED, e.DELETED), True), e.RESTORED)
        for state in ("uploaded", "probed", "rendering"):
            self.assertIsNone(a({"state": state}, [], True), state)

    def test_nothing_without_a_change_of_state(self):
        for state in ("ready", "partial", "failed", "deleted"):
            self.assertIsNone(self.decide.announcement({"state": state}, [], False), state)


class Announce(unittest.TestCase):
    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant()
        self.endpoint, _ = self.stack.endpoint()

    def tearDown(self):
        self.stack.close()

    def ready_upload(self, at=T0 + 100, **extra):
        uploaded = env.asset(state="uploaded", at=0, version=1, created=at - 30, kinds=(), **extra)
        uploaded.pop("updated_at")
        self.stack.store(uploaded)
        ready = env.asset(state="ready", at=at, version=4, created=at - 30, asset_id=uploaded["asset_id"], **extra)
        self.stack.store(ready)
        return ready

    def types(self):
        return [e["type"] for e in self.stack.events()]

    def test_an_upload_that_becomes_ready_is_announced_once(self):
        record = self.ready_upload()
        changes = [("INSERT", record, T0 + 70), ("MODIFY", record, T0 + 80), ("MODIFY", record, T0 + 100)]
        self.stack.batch(*changes)
        self.stack.batch(*changes)                  # the same batch again, as Lambda retries it
        self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual(self.types(), ["asset.ready"])
        self.assertEqual(self.stack.sqs.bodies(), [{"tenant_id": env.TENANT, "event_id": self.stack.events()[0]["event_id"],
                                                    "endpoint_id": self.endpoint["endpoint_id"]}])
        self.assertTrue(self.stack.events()[0]["fanned_out"])

    def test_rendering_again_does_not_announce_again(self):
        record = self.ready_upload()
        self.stack.batch(("MODIFY", record, T0 + 100))
        rendering = self.stack.changed(record, T0 + 500, state="rendering")
        self.stack.batch(("MODIFY", rendering, T0 + 500))
        ready = self.stack.changed(rendering, T0 + 520, state="ready")
        self.stack.batch(("MODIFY", ready, T0 + 520))
        self.assertEqual(self.types(), ["asset.ready"])
        self.assertEqual(len(self.stack.sqs.bodies()), 1)

    def test_a_change_that_is_not_a_change_of_state_announces_nothing(self):
        # a record ready long ago, rewritten now (a release step, a rendition's key): updated_at is old
        old = env.asset(state="ready", at=T0 - 86400 * 300)
        self.stack.store(old)
        self.stack.batch(("MODIFY", old, T0 + 5))
        self.assertEqual(self.types(), [])
        self.assertEqual(self.stack.entries("asset#"), [])

    def test_a_tenant_without_endpoints_costs_one_query(self):
        self.stack.tenant(env.OTHER)
        record = env.asset(env.OTHER, at=T0 + 100)
        self.stack.store(record)
        before = len(self.stack.dynamo.calls)
        answer = self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual(self.stack.dynamo.calls[before:], [("query", "webhooks")])
        self.assertEqual(answer["outcomes"], {"no_endpoints": 1})
        self.assertEqual(self.stack.events(env.OTHER), [])

    def test_failed_each_time_deleted_and_restored(self):
        record = self.ready_upload()
        self.stack.batch(("MODIFY", record, T0 + 100))
        deleted = self.stack.changed(record, T0 + 200, state="deleted")
        self.stack.batch(("MODIFY", deleted, T0 + 200))
        self.stack.batch(("MODIFY", deleted, T0 + 200))
        restored = self.stack.changed(deleted, T0 + 300, state="ready")
        self.stack.batch(("MODIFY", restored, T0 + 300))
        failed = env.asset(state="failed", at=T0 + 50, version=3, failure_reason="render_failed")
        self.stack.store(failed)
        self.stack.batch(("MODIFY", failed, T0 + 50))
        again = self.stack.changed(self.stack.changed(failed, T0 + 60, state="rendering"), T0 + 70, state="failed")
        self.stack.batch(("MODIFY", again, T0 + 61))
        self.assertEqual(sorted(self.types()), sorted(["asset.ready", "asset.deleted", "asset.restored",
                                                       "asset.failed", "asset.failed"]))

    def test_a_removed_record_is_announced_deleted_once(self):
        record = self.ready_upload()
        self.stack.batch(("MODIFY", record, T0 + 100))
        deleted = self.stack.changed(record, T0 + 200, state="deleted")
        self.stack.batch(("MODIFY", deleted, T0 + 200))
        self.stack.dynamo.remove_plain("assets", env.TENANT, record["asset_id"])
        self.stack.batch(("REMOVE", (env.TENANT, record["asset_id"]), T0 + 900))
        self.assertEqual(self.types().count("asset.deleted"), 1)
        other = self.ready_upload()
        self.stack.batch(("MODIFY", other, T0 + 100))
        self.stack.dynamo.remove_plain("assets", env.TENANT, other["asset_id"])
        self.stack.batch(("REMOVE", (env.TENANT, other["asset_id"]), T0 + 900))
        self.stack.batch(("REMOVE", (env.TENANT, other["asset_id"]), T0 + 900))
        gone = [json.loads(e["payload"]) for e in self.stack.events() if e.get("asset_id") == other["asset_id"]
                and e["type"] == "asset.deleted"]
        self.assertEqual(len(gone), 1)
        self.assertEqual(gone[0]["data"], {"asset": {"asset_id": other["asset_id"], "tenant_id": env.TENANT,
                                                     "state": "deleted"}, "removed": True})

    def test_a_missing_record_without_its_remove_waits(self):
        answer = self.stack.batch(("MODIFY", (env.TENANT, "ast-gone"), T0))
        self.assertEqual(answer["outcomes"], {"not_found": 1})
        self.assertEqual(self.types(), [])

    def test_a_stopped_fan_out_is_finished_by_the_retry(self):
        record = self.ready_upload()
        self.stack.sqs.refuse_next = 1
        answer = self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual(len(answer["batchItemFailures"]), 1)
        self.assertEqual(self.types(), ["asset.ready"])
        self.assertFalse(self.stack.events()[0]["fanned_out"])
        answer = self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual(answer["outcomes"], {"finished": 1})
        self.assertEqual(len(self.stack.sqs.bodies()), 1)
        self.assertTrue(self.stack.events()[0]["fanned_out"])

    def test_endpoints_get_the_types_they_asked_for(self):
        deletions, _ = self.stack.endpoint(events=["asset.deleted"])
        paused, _ = self.stack.endpoint()
        from common import webhook_store
        webhook_store.change_endpoint(env.TENANT, paused["endpoint_id"], {"status": "disabled"})
        record = self.ready_upload()
        self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual([b["endpoint_id"] for b in self.stack.sqs.bodies()], [self.endpoint["endpoint_id"]])
        deleted = self.stack.changed(record, T0 + 200, state="deleted")
        self.stack.batch(("MODIFY", deleted, T0 + 200))
        self.assertEqual(sorted(b["endpoint_id"] for b in self.stack.sqs.bodies()[1:]),
                         sorted([self.endpoint["endpoint_id"], deletions["endpoint_id"]]))

    def test_only_disabled_endpoints_still_keep_events(self):
        from common import webhook_store
        webhook_store.change_endpoint(env.TENANT, self.endpoint["endpoint_id"], {"status": "disabled"})
        record = self.ready_upload()
        self.stack.batch(("MODIFY", record, T0 + 100))
        self.assertEqual(self.types(), ["asset.ready"])
        self.assertEqual(self.stack.sqs.bodies(), [])

    def test_a_change_without_a_stream_time_counts_as_recent(self):
        record = self.ready_upload(at=T0 + 100)
        answer = self.stack.announce.handle(env.stream_event(("MODIFY", record, None)), now=T0 + 160)
        self.assertEqual(answer["outcomes"], {"asset.ready": 1})


class Body(unittest.TestCase):
    """What an event says about its asset: the APIs' view, kinds from the registry."""

    def setUp(self):
        self.stack = env.Stack()
        self.stack.tenant()
        self.stack.endpoint()

    def tearDown(self):
        self.stack.close()

    def body_of(self, record):
        self.stack.batch(("MODIFY", record, record["updated_at"]))
        return json.loads(self.stack.events()[-1]["payload"])

    def test_the_body_is_the_apis_view(self):
        record = env.asset(at=T0, metadata={"note": "x" * 5000})
        self.stack.store(record)
        body = self.body_of(record)
        from common import views
        self.assertEqual(body["data"]["asset"], views.summary(record))
        self.assertEqual(body["type"], "asset.ready")
        self.assertEqual(body["id"], self.stack.events()[-1]["event_id"])
        self.assertEqual(set(body), {"id", "type", "created_at", "tenant_id", "data", "version"})
        text = json.dumps(body)
        for absent in ("metadata", "original_key", "rendition_sizes", "x" * 50):
            self.assertNotIn(absent, text)

    def test_a_kind_added_to_the_registry_is_listed_and_a_removed_one_is_not(self):
        field = self.stack.profiles.add("storyboard")
        record = env.asset(at=T0, **{field: "file/storyboard"})
        self.stack.store(record)
        self.assertIn("storyboard", self.body_of(record)["data"]["asset"]["renditions"])
        kinds = self.stack.profiles.kinds()
        gone = [k for k in kinds if k != "storyboard"][0]
        self.stack.profiles.remove(gone)
        other = env.asset(at=T0)
        self.stack.store(other)
        self.assertNotIn(gone, self.body_of(other)["data"]["asset"]["renditions"])

    def test_the_catalog_read_projects_the_registry(self):
        import catalog
        field = self.stack.profiles.add("storyboard")
        self.assertIn(field, catalog.attributes())
        self.assertNotIn("metadata", catalog.attributes())
        from common import views
        self.assertTrue(set(views.PUBLIC) <= set(catalog.attributes()))


if __name__ == "__main__":
    unittest.main()
