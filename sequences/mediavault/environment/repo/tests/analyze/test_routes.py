"""The tenant's routes and the operator actions of mv-analyze, over fakes of the catalog and the
ingest bucket.

What matters most here is what analysis leaves alone: the asset's record is never written (the probe's
findings stay as they are), a deleted asset is hidden like the portal hides it and comes back with its
analysis on restore, and the store is never what decides whether an asset is shown.
"""

from __future__ import annotations

import os
import unittest

from tests.analyze import analyze_env
from tests.analyze.analyze_env import OTHER, TENANT, blocks, spread

WRITES = ("put_item", "update_item", "delete_item", "transact_write_items", "batch_write_item")


class Routes(unittest.TestCase):
    def setUp(self):
        self.stack = analyze_env.Stack()

    def tearDown(self):
        self.stack.close()

    def test_a_video_gets_scenes_and_loudness(self):
        video = self.stack.asset("video", blocks((10, 6000), (250, 6000)), duration_ms=26000)
        status, body = self.stack.call("POST", video["asset_id"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "current")
        self.assertEqual(set(body["results"]), {"scenes", "loudness"})
        self.assertEqual(body["results"]["scenes"]["count"], 2)
        self.assertEqual(body["media"], {"media_type": "video", "duration_ms": 26000, "frame_width": 1280,
                                         "frame_height": 720})
        self.assertNotIn("fingerprint", body)
        status, again = self.stack.call("GET", video["asset_id"])
        self.assertEqual((status, again["results"]), (200, body["results"]))

    def test_an_audio_asset_gets_loudness_only(self):
        audio = self.stack.asset("audio", spread(8000), duration_ms=8000)
        status, body = self.stack.call("POST", audio["asset_id"])
        self.assertEqual((status, set(body["results"])), (200, {"loudness"}))
        self.assertEqual(body["settings"], {"reference_lufs": -23.0})
        status, body = self.stack.call("POST", audio["asset_id"], body={"analyses": ["scenes"]})
        self.assertEqual((status, body["error"]), (409, "not_applicable"))

    def test_images_have_nothing_to_analyse(self):
        image = self.stack.asset("image", spread(500))
        for method in ("POST", "GET"):
            status, body = self.stack.call(method, image["asset_id"])
            self.assertEqual((status, body["error"]), (409, "not_applicable"))

    def test_settings_and_body(self):
        video = self.stack.asset("video", spread(4000))
        for body, field in (({"scene_threshold": 3}, "scene_threshold"), ({"reference_lufs": 0}, "reference_lufs"),
                            ({"analyses": "scenes"}, "analyses"), ({"analyses": ["colour"]}, "colour"),
                            ({"threshold": 0.4}, "threshold")):
            status, answer = self.stack.call("POST", video["asset_id"], body=body)
            self.assertEqual((status, answer["error"]), (400, "bad_request"), body)
            self.assertIn(field, answer["message"])
        status, answer = self.stack.call("POST", video["asset_id"], body={"analyses": ["scenes"], "scene_threshold": 0.5})
        self.assertEqual((status, answer["settings"]), (200, {"scene_threshold": 0.5}))

    def test_only_finished_assets_are_analysed(self):
        for state in ("uploaded", "probed", "rendering", "failed"):
            asset = self.stack.asset("video", spread(1000), state=state)
            status, body = self.stack.call("POST", asset["asset_id"])
            self.assertEqual((status, body["error"]), (409, "not_ready"), state)
        partial = self.stack.asset("video", spread(1000), state="partial")
        self.assertEqual(self.stack.call("POST", partial["asset_id"])[0], 200)

    def test_the_record_is_never_written(self):
        video = self.stack.asset("video", spread(5000), sha256="ab" * 32)
        before = self.stack.record(video)
        self.stack.dynamo.calls.clear()
        self.assertEqual(self.stack.call("POST", video["asset_id"])[0], 200)
        self.assertEqual(self.stack.record(video), before)
        writes = [(call, table) for call, table in self.stack.dynamo.calls if call in WRITES]
        self.assertEqual(writes, [("put_item", "analysis")])

    def test_one_ranged_read_of_the_original(self):
        video = self.stack.asset("video", os.urandom(3 * 1024 * 1024))
        status, body = self.stack.call("POST", video["asset_id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(self.stack.s3.reads), 1)
        read = self.stack.s3.reads[0]
        self.assertEqual(read["Key"], video["original_key"])
        self.assertEqual(read["Range"], f"bytes=0-{16 + self.stack.source.SAMPLE_BYTES - 1}")
        self.assertEqual(body["sampled_bytes"], self.stack.source.SAMPLE_BYTES)

    def test_originals_that_cannot_be_analysed(self):
        unknown = self.stack.asset("video", data=b"XXXX" + bytes(12) + spread(1000))
        status, body = self.stack.call("POST", unknown["asset_id"])
        self.assertEqual((status, body["error"]), (409, "unsupported_container"))
        mismatch = self.stack.asset("video", data=analyze_env.original("audio", spread(1000)))
        status, body = self.stack.call("POST", mismatch["asset_id"])
        self.assertEqual((status, body["error"]), (409, "unsupported_container"))
        unreadable = self.stack.asset("audio", spread(1000))
        self.stack.s3.refuse[unreadable["original_key"]] = "AccessDenied"
        status, body = self.stack.call("POST", unreadable["asset_id"])
        self.assertEqual((status, body["error"]), (409, "original_unreadable"))
        self.assertIn("AccessDenied", body["message"])
        keyless = self.stack.asset("video", spread(1000))
        record = self.stack.record(keyless)
        del record["original_key"]
        self.stack.dynamo.put_plain("assets", record)
        status, body = self.stack.call("POST", keyless["asset_id"])
        self.assertEqual((status, body["error"]), (409, "no_original"))

    def test_the_portal_rules_for_who_sees_what(self):
        video = self.stack.asset("video", spread(4000))
        self.assertEqual(self.stack.call("GET", video["asset_id"])[1]["error"], "not_analyzed")
        self.assertEqual(self.stack.call("POST", video["asset_id"], tenant=OTHER)[1]["error"], "not_found")
        self.assertEqual(self.stack.call("POST", video["asset_id"], tenant=None)[0], 401)
        self.assertEqual(self.stack.call("POST", video["asset_id"], tenant="t-devnobody")[1]["error"], "unknown_tenant")
        self.assertEqual(self.stack.call("GET", "ast-" + "0" * 20)[1]["error"], "not_found")

    def test_a_deleted_asset_is_hidden_and_comes_back_with_its_analysis(self):
        video = self.stack.asset("video", spread(4000))
        self.assertEqual(self.stack.call("POST", video["asset_id"])[0], 200)
        record = self.stack.record(video)
        self.stack.dynamo.put_plain("assets", dict(record, state="deleted"))
        for method in ("GET", "POST"):
            status, body = self.stack.call(method, video["asset_id"])
            self.assertEqual((status, body["error"]), (404, "not_found"), method)
        self.stack.dynamo.put_plain("assets", dict(record, state="ready"))
        status, body = self.stack.call("GET", video["asset_id"])
        self.assertEqual((status, body["status"]), (200, "current"))

    def test_an_analysis_of_another_original_is_stale(self):
        video = self.stack.asset("video", spread(4000), sha256="ab" * 32)
        self.stack.call("POST", video["asset_id"])
        record = self.stack.record(video)
        self.stack.dynamo.put_plain("assets", dict(record, sha256="cd" * 32))
        self.assertEqual(self.stack.call("GET", video["asset_id"])[1]["status"], "stale")
        self.assertEqual(self.stack.call("POST", video["asset_id"])[1]["status"], "current")

    def test_an_older_analyzer_is_stale(self):
        video = self.stack.asset("video", spread(4000))
        self.stack.call("POST", video["asset_id"])
        self.stack.analysis.ANALYZER += 1
        try:
            self.assertEqual(self.stack.call("GET", video["asset_id"])[1]["status"], "stale")
        finally:
            self.stack.analysis.ANALYZER -= 1

    def test_a_later_analysis_is_not_overwritten_by_an_earlier_one(self):
        from common import analysis_store
        video = self.stack.asset("video", spread(4000))
        newer = {"tenant_id": TENANT, "asset_id": video["asset_id"], "analyzer": 1, "analyzed_at": 4_000_000_000,
                 "fingerprint": "x", "media": {}, "results": {}, "settings": {}}
        analysis_store.put(newer)
        with self.assertRaises(analysis_store.Overtaken):
            analysis_store.put(dict(newer, analyzed_at=3_000_000_000))
        self.assertEqual(analysis_store.get(TENANT, video["asset_id"])["analyzed_at"], 4_000_000_000)

    def test_unknown_routes(self):
        response = self.stack.handler.handler({"httpMethod": "DELETE", "resource": "/assets/{id}/analysis",
                                               "headers": {"X-Tenant-Id": TENANT}}, None)
        self.assertEqual(response["statusCode"], 404)
        self.assertEqual(response["headers"]["Cache-Control"], "private, no-store")


class Actions(unittest.TestCase):
    def setUp(self):
        self.stack = analyze_env.Stack()

    def tearDown(self):
        self.stack.close()

    def test_analyze_show_forget(self):
        video = self.stack.asset("video", spread(4000))
        answer = self.stack.act("analyze", tenant_id=TENANT, asset_id=video["asset_id"], analyses=["loudness"])
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(set(answer["analysis"]["results"]), {"loudness"})
        shown = self.stack.act("show", tenant_id=TENANT, asset_id=video["asset_id"])
        self.assertEqual(shown["analysis"]["results"], answer["analysis"]["results"])
        self.assertEqual(self.stack.act("forget", tenant_id=TENANT, asset_id=video["asset_id"]),
                         {"ok": True, "removed": True})
        self.assertEqual(self.stack.act("show", tenant_id=TENANT, asset_id=video["asset_id"])["error"], "not_analyzed")

    def test_every_action_names_one_tenant(self):
        for action in ("analyze", "show", "forget", "stats", "prune"):
            self.assertEqual(self.stack.act(action)["error"], "bad_request", action)
            self.assertEqual(self.stack.act(action, tenant_id="t-devnobody")["error"], "unknown_tenant", action)
        self.assertEqual(self.stack.act("everything")["error"], "unknown_action")

    def test_refusals_carry_the_routes_codes(self):
        image = self.stack.asset("image", spread(400))
        answer = self.stack.act("analyze", tenant_id=TENANT, asset_id=image["asset_id"])
        self.assertEqual((answer["ok"], answer["error"]), (False, "not_applicable"))
        self.assertEqual(self.stack.act("analyze", tenant_id=TENANT, asset_id="ast-none")["error"], "not_found")

    def test_stats_count_one_tenant(self):
        for _ in range(3):
            self.stack.act("analyze", tenant_id=TENANT, asset_id=self.stack.asset("audio", spread(800))["asset_id"])
        self.stack.act("analyze", tenant_id=OTHER,
                       asset_id=self.stack.asset("audio", spread(800), tenant_id=OTHER)["asset_id"])
        self.assertEqual(self.stack.act("stats", tenant_id=TENANT),
                         {"ok": True, "tenant_id": TENANT, "items": 3, "by_analyzer": {"1": 3}, "older_analyzer": 0})

    def test_prune_removes_only_what_has_no_record(self):
        kept, deleted, gone = (self.stack.asset("audio", spread(800)) for _ in range(3))
        for asset in (kept, deleted, gone):
            self.stack.act("analyze", tenant_id=TENANT, asset_id=asset["asset_id"])
        self.stack.dynamo.put_plain("assets", dict(self.stack.record(deleted), state="deleted"))
        self.stack.dynamo.remove_plain("assets", TENANT, gone["asset_id"])
        answer = self.stack.act("prune", tenant_id=TENANT)
        self.assertEqual((answer["checked"], answer["removed"], answer["next"]), (3, [gone["asset_id"]], None))
        self.assertEqual(self.stack.act("stats", tenant_id=TENANT)["items"], 2)


if __name__ == "__main__":
    unittest.main()
