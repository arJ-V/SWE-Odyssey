"""One asset in the portal: the full view, its status, its files, and several at once."""

from __future__ import annotations

import unittest

from tests.portal import portal_env
from tests.portal.portal_env import EPOCH


class AssetCase(unittest.TestCase):
    def setUp(self):
        self.dynamo = portal_env.install()
        self.profiles = portal_env.Profiles()
        self.handler = portal_env.load()
        portal_env.tenant(self.dynamo)
        portal_env.tenant(self.dynamo, portal_env.OTHER)
        self.kinds = portal_env.standard_renditions("video")
        self.video = portal_env.asset(self.dynamo, name="Harbour Dawn.mov", size=50_000, renditions=self.kinds,
                                      created=EPOCH, probed_at=EPOCH + 2, rendered_at=EPOCH + 9, updated=EPOCH + 9,
                                      declared_size=50_000, sha256="ab" * 32,
                                      metadata={"title": "Harbour at dawn", "camera": "B"})

    def tearDown(self):
        portal_env.unload()
        portal_env.uninstall()
        self.profiles.close()

    def get(self, path: str, **kwargs) -> tuple[int, dict]:
        return portal_env.get(self.handler, path, **kwargs)

    def ok(self, path: str, **kwargs) -> dict:
        status, body = self.get(path, **kwargs)
        self.assertEqual(status, 200, body)
        return body

    def refused(self, path: str, status: int, code: str, **kwargs) -> dict:
        got, body = self.get(path, **kwargs)
        self.assertEqual((got, body.get("error")), (status, code), body)
        return body


class Detail(AssetCase):
    def test_the_full_view(self):
        view = self.ok(f"/assets/{self.video['asset_id']}")
        self.assertEqual(view["original_name"], "Harbour Dawn.mov")
        self.assertEqual(view["metadata"], {"title": "Harbour at dawn", "camera": "B"})
        self.assertEqual(view["declared_size_bytes"], 50_000)
        self.assertEqual(view["sha256"], "ab" * 32)
        self.assertTrue(view["deliverable"])
        self.assertEqual([step["step"] for step in view["timeline"]], ["registered", "inspected", "rendered"])
        self.assertEqual(view["timeline"][0]["time"], "2026-05-01T00:00:00Z")
        self.assertEqual(view["probed"], "2026-05-01T00:00:02Z")

    def test_files_are_the_original_then_one_entry_per_rendition_on_the_record(self):
        view = self.ok(f"/assets/{self.video['asset_id']}")
        files = view["files"]
        self.assertEqual(files[0]["kind"], "original")
        self.assertEqual(files[0]["role"], "original")
        self.assertEqual(files[0]["size_bytes"], 50_000)
        self.assertEqual(files[0]["filename"], "Harbour Dawn.mov")
        self.assertEqual(files[0]["content_type"], "video/quicktime")
        self.assertEqual([f["kind"] for f in files[1:]], sorted(self.kinds))
        for entry in files[1:]:
            profile = self.profiles.profile(entry["kind"])
            self.assertEqual(entry["content_type"], profile["content_type"])
            self.assertEqual(entry["filename"], profile["filename"])
            self.assertEqual(entry["size_bytes"], self.kinds[entry["kind"]])
            self.assertEqual(entry["delivery"], {"api": "DeliveryAPI",
                                                 "path": f"/assets/{self.video['asset_id']}/renditions/{entry['kind']}"})

    def test_no_answer_shows_where_files_are_stored(self):
        for path in (f"/assets/{self.video['asset_id']}", f"/assets/{self.video['asset_id']}/renditions"):
            text = str(self.ok(path))
            self.assertNotIn("original_key", text)
            self.assertNotIn(f"of {self.video['asset_id']})", text, "a key was shown")
            self.assertNotIn("bucket", text)

    def test_metadata_can_be_left_out(self):
        view = self.ok(f"/assets/{self.video['asset_id']}", query={"metadata": "false"})
        self.assertNotIn("metadata", view)
        self.assertEqual(view["metadata_keys"], 2)

    def test_only_kinds_with_a_profile_are_files(self):
        record = dict(self.video, asset_id="ast-ffffffffffffffff0001", stray_key="(a key no profile names)")
        self.dynamo.put_plain("assets", record)
        kinds = [f["kind"] for f in self.ok(f"/assets/{record['asset_id']}")["files"]]
        self.assertEqual(kinds, ["original"] + sorted(self.kinds))

    def test_a_rendition_without_a_recorded_size_is_listed_without_one(self):
        kind = sorted(self.kinds)[0]
        record = portal_env.asset(self.dynamo, renditions=self.kinds)
        sizes = dict(record["rendition_sizes"])
        del sizes[kind]
        self.dynamo.put_plain("assets", dict(record, rendition_sizes=sizes))
        entry = next(f for f in self.ok(f"/assets/{record['asset_id']}")["files"] if f["kind"] == kind)
        self.assertNotIn("size_bytes", entry)

    def test_another_tenants_asset_and_a_deleted_one_look_like_no_asset(self):
        theirs = portal_env.asset(self.dynamo, portal_env.OTHER)
        removed = portal_env.asset(self.dynamo, state="deleted", renditions=self.kinds)
        for asset_id in (theirs["asset_id"], removed["asset_id"], "ast-00000000000000000000", "x" * 100):
            body = self.refused(f"/assets/{asset_id}", 404, "not_found")
            self.assertEqual(body["message"], "no such asset")
            for suffix in ("/status", "/renditions"):
                self.refused(f"/assets/{asset_id}{suffix}", 404, "not_found")

    def test_a_failed_asset(self):
        failed = portal_env.asset(self.dynamo, state="failed", failure_reason="render_failed")
        view = self.ok(f"/assets/{failed['asset_id']}")
        self.assertEqual(view["failure"]["reason"], "render_failed")
        self.assertFalse(view["deliverable"])

    def test_a_reason_without_a_sentence_still_shows_its_code(self):
        failed = portal_env.asset(self.dynamo, state="failed", failure_reason="some_new_reason")
        view = self.ok(f"/assets/{failed['asset_id']}")
        self.assertEqual(view["failure"]["reason"], "some_new_reason")
        self.assertTrue(view["failure"]["message"])

    def test_a_state_without_a_word_of_its_own_is_shown_as_itself(self):
        odd = portal_env.asset(self.dynamo, state="quarantined")
        self.assertEqual(self.ok(f"/assets/{odd['asset_id']}")["status"], "quarantined")


class Status(AssetCase):
    def test_a_finished_asset(self):
        status = self.ok(f"/assets/{self.video['asset_id']}/status")
        self.assertEqual(status["state"], "ready")
        self.assertTrue(status["finished"])
        self.assertTrue(status["deliverable"])
        self.assertEqual(status["renditions"], sorted(self.kinds))
        self.assertNotIn("pending", status)

    def test_an_asset_being_rendered_lists_what_applies_and_is_not_there_yet(self):
        first = sorted(self.kinds)[0]
        working = portal_env.asset(self.dynamo, state="rendering", renditions={first: 10})
        status = self.ok(f"/assets/{working['asset_id']}/status")
        self.assertFalse(status["finished"])
        self.assertEqual(status["status"], "processing")
        self.assertEqual(status["renditions"], [first])
        self.assertEqual(status["pending"], sorted(set(self.kinds) - {first}))

    def test_pending_follows_the_profiles_applies_to(self):
        self.profiles.add("proxy", applies_to=("audio",))
        self.handler = portal_env.load()
        working = portal_env.asset(self.dynamo, state="rendering", media="audio")
        pending = self.ok(f"/assets/{working['asset_id']}/status")["pending"]
        self.assertIn("proxy", pending)
        self.assertEqual(pending, sorted(portal_env.standard_renditions("audio")))

    def test_nothing_is_pending_before_inspection_or_after_the_pipeline_stopped(self):
        incoming = portal_env.asset(self.dynamo, state="uploaded", media="video", size=None, media_type=None)
        self.assertEqual(self.ok(f"/assets/{incoming['asset_id']}/status")["pending"], [])
        partial = portal_env.asset(self.dynamo, state="partial", renditions={sorted(self.kinds)[0]: 10})
        status = self.ok(f"/assets/{partial['asset_id']}/status")
        self.assertNotIn("pending", status)
        self.assertEqual(status["status"], "partially_ready")
        self.assertTrue(status["deliverable"])

    def test_status_does_not_read_metadata(self):
        self.ok(f"/assets/{self.video['asset_id']}/status")
        projected = self.dynamo.projections()[-1]
        self.assertIsNotNone(projected)
        self.assertNotIn("metadata", projected)


class Renditions(AssetCase):
    def test_the_list(self):
        body = self.ok(f"/assets/{self.video['asset_id']}/renditions")
        self.assertEqual([f["kind"] for f in body["files"]], ["original"] + sorted(self.kinds))
        self.assertEqual(body["state"], "ready")

    def test_one_kind(self):
        kind = sorted(self.kinds)[0]
        body = self.ok(f"/assets/{self.video['asset_id']}/renditions/{kind}")
        self.assertEqual(body["kind"], kind)
        self.assertEqual(body["size_bytes"], self.kinds[kind])
        self.assertEqual(body["asset_id"], self.video["asset_id"])
        original = self.ok(f"/assets/{self.video['asset_id']}/renditions/original")
        self.assertEqual(original["role"], "original")

    def test_an_unknown_kind_and_a_kind_the_asset_lacks(self):
        self.refused(f"/assets/{self.video['asset_id']}/renditions/hologram", 404, "unknown_kind")
        image_only = sorted(set(portal_env.standard_renditions("image")) - set(portal_env.standard_renditions("audio")))
        audio = portal_env.asset(self.dynamo, media="audio", renditions=portal_env.standard_renditions("audio"))
        if image_only:
            self.refused(f"/assets/{audio['asset_id']}/renditions/{image_only[0]}", 404, "rendition_not_found")
        no_original = portal_env.asset(self.dynamo, state="uploaded", original_key=None)
        self.dynamo.put_plain("assets", {k: v for k, v in no_original.items() if k != "original_key"})
        self.refused(f"/assets/{no_original['asset_id']}/renditions/original", 404, "rendition_not_found")

    def test_a_retired_kind_is_gone_for_every_asset(self):
        kind = sorted(self.kinds)[0]
        self.profiles.retire(kind)
        self.handler = portal_env.load()
        body = self.refused(f"/assets/{self.video['asset_id']}/renditions/{kind}", 410, "gone")
        self.assertIn(kind, body["message"])
        other = portal_env.asset(self.dynamo, media="audio")
        self.refused(f"/assets/{other['asset_id']}/renditions/{kind}", 410, "gone")
        self.assertNotIn(kind, [f["kind"] for f in self.ok(f"/assets/{self.video['asset_id']}")["files"]])

    def test_a_retired_kind_is_gone_even_while_its_profile_is_still_there(self):
        kind = sorted(self.kinds)[0]
        self.profiles.retire(kind, keep_profile=True)
        self.handler = portal_env.load()
        self.refused(f"/assets/{self.video['asset_id']}/renditions/{kind}", 410, "gone")

    def test_files_are_described_in_any_state_and_deliverable_says_whether_links_are_handed_out(self):
        working = portal_env.asset(self.dynamo, state="rendering", renditions={sorted(self.kinds)[0]: 10})
        body = self.ok(f"/assets/{working['asset_id']}/renditions")
        self.assertFalse(body["deliverable"])
        self.assertEqual(len(body["files"]), 2)


class Lookup(AssetCase):
    def lookup(self, body) -> tuple[int, dict]:
        return portal_env.call(self.handler, "POST", "/assets/lookup", body=body)

    def test_summaries_in_the_order_asked_and_the_rest_not_found(self):
        image = portal_env.asset(self.dynamo, media="image", renditions=portal_env.standard_renditions("image"))
        theirs = portal_env.asset(self.dynamo, portal_env.OTHER)
        removed = portal_env.asset(self.dynamo, state="deleted")
        asked = [image["asset_id"], theirs["asset_id"], self.video["asset_id"], removed["asset_id"],
                 "ast-nothing", image["asset_id"]]
        status, body = self.lookup({"asset_ids": asked})
        self.assertEqual(status, 200, body)
        self.assertEqual([a["asset_id"] for a in body["assets"]], [image["asset_id"], self.video["asset_id"]])
        self.assertEqual(body["not_found"], [theirs["asset_id"], removed["asset_id"], "ast-nothing"])
        self.assertEqual(body["assets"][1]["renditions"], sorted(self.kinds))

    def test_many_ids_are_read_in_batches_and_unprocessed_keys_asked_again(self):
        records = [portal_env.asset(self.dynamo) for _ in range(30)]
        self.dynamo.unprocessed_rounds = 2
        status, body = self.lookup({"asset_ids": [r["asset_id"] for r in records]})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["assets"]), 30)
        self.assertEqual(body["not_found"], [])
        self.assertGreaterEqual(len([c for c, _ in self.dynamo.calls if c == "batch_get_item"]), 3)

    def test_bad_bodies(self):
        for body in (None, "not json", [], {}, {"asset_ids": []}, {"asset_ids": "ast-1"}, {"asset_ids": [1]},
                     {"asset_ids": ["ast-1"], "fields": ["x"]}, {"asset_ids": [f"ast-{i}" for i in range(101)]}):
            status, answer = self.lookup(body)
            self.assertEqual((status, answer["error"]), (400, "bad_request"), body)

    def test_ids_that_cannot_be_asset_ids_are_not_found_without_a_read(self):
        status, body = self.lookup({"asset_ids": ["a/b", "x" * 80]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["not_found"], ["a/b", "x" * 80])


if __name__ == "__main__":
    unittest.main()
