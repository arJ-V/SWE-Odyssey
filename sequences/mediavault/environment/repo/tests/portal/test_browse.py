"""`GET /assets` and `GET /activity`: filters, sorting, paging, facets, and what is never listed."""

from __future__ import annotations

import time
import unittest

from tests.portal import portal_env
from tests.portal.portal_env import DAY, EPOCH


class BrowseCase(unittest.TestCase):
    def setUp(self):
        self.dynamo = portal_env.install()
        self.profiles = portal_env.Profiles()
        self.handler = portal_env.load()
        portal_env.tenant(self.dynamo)
        portal_env.tenant(self.dynamo, portal_env.OTHER)

    def tearDown(self):
        portal_env.unload()
        portal_env.uninstall()
        self.profiles.close()

    def browse(self, **query) -> tuple[int, dict]:
        return portal_env.call(self.handler, "GET", "/assets", query=query)

    def ok(self, **query) -> dict:
        status, body = self.browse(**query)
        self.assertEqual(status, 200, body)
        return body

    def ids(self, body: dict) -> list[str]:
        return [a["asset_id"] for a in body["assets"]]

    def all_pages(self, **query) -> list[str]:
        seen, token = [], None
        for _ in range(100):
            body = self.ok(**dict(query, **({"cursor": token} if token else {})))
            seen += self.ids(body)
            token = body["next_cursor"]
            if token is None:
                return seen
        self.fail("the listing did not end")


class Listing(BrowseCase):
    def setUp(self):
        super().setUp()
        d = self.dynamo
        self.video = portal_env.asset(d, name="Harbour Dawn.mov", created=EPOCH + 1 * DAY, size=50_000,
                                      renditions=portal_env.standard_renditions("video"))
        self.image = portal_env.asset(d, media="image", name="harbour-map.png", created=EPOCH + 2 * DAY, size=8_000,
                                      renditions=portal_env.standard_renditions("image"))
        self.audio = portal_env.asset(d, media="audio", name="Gulls.mp3", created=EPOCH + 3 * DAY, size=30_000,
                                      renditions=portal_env.standard_renditions("audio"))
        self.failed = portal_env.asset(d, state="failed", name="broken.mov", created=EPOCH + 4 * DAY, size=10,
                                       failure_reason="unsupported_container")
        self.incoming = portal_env.asset(d, state="uploaded", name="incoming.mov", created=EPOCH + 5 * DAY, size=None,
                                         media="video")
        self.removed = portal_env.asset(d, state="deleted", name="Harbour Removed.mov", created=EPOCH + 6 * DAY,
                                        renditions=portal_env.standard_renditions("video"))
        self.theirs = portal_env.asset(d, portal_env.OTHER, name="Harbour Theirs.mov", created=EPOCH + 1 * DAY)

    def test_newest_first_by_default_and_only_the_callers_assets(self):
        body = self.ok()
        self.assertEqual(self.ids(body), [self.incoming["asset_id"], self.failed["asset_id"], self.audio["asset_id"],
                                          self.image["asset_id"], self.video["asset_id"]])
        self.assertEqual((body["count"], body["total"], body["sort"], body["order"]), (5, 5, "created", "desc"))
        self.assertIsNone(body["next_cursor"])
        self.assertEqual(body["tenant_id"], portal_env.TENANT)

    def test_a_deleted_asset_is_never_listed_counted_or_found_by_name(self):
        body = self.ok(name="removed")
        self.assertEqual(body["assets"], [])
        self.assertEqual(body["total"], 0)
        everything = self.ok()
        self.assertNotIn(self.removed["asset_id"], self.ids(everything))
        self.assertNotIn("deleted", everything["facets"]["state"])
        self.assertEqual(sum(everything["facets"]["state"].values()), everything["total"])

    def test_deleted_is_not_a_state_a_client_may_ask_for(self):
        status, body = self.browse(state="deleted")
        self.assertEqual((status, body["error"]), (400, "bad_query"))

    def test_an_asset_that_leaves_deleted_is_listed_again(self):
        self.dynamo.put_plain("assets", dict(self.removed, state="ready", version=self.removed["version"] + 1))
        self.assertIn(self.removed["asset_id"], self.ids(self.ok()))

    def test_filter_by_state_and_media(self):
        self.assertEqual(self.ids(self.ok(state="failed")), [self.failed["asset_id"]])
        self.assertEqual(set(self.ids(self.ok(media="image,audio"))), {self.image["asset_id"], self.audio["asset_id"]})
        self.assertEqual(self.ids(self.ok(state=["ready"], media=["video"])), [self.video["asset_id"]])

    def test_filter_by_creation_time(self):
        body = self.ok(created_from="2026-05-03", created_to="2026-05-05")
        self.assertEqual(self.ids(body), [self.audio["asset_id"], self.image["asset_id"]])
        self.assertEqual(body["filters"], {"created_from": EPOCH + 2 * DAY, "created_to": EPOCH + 4 * DAY})
        self.assertNotIn(self.failed["asset_id"], self.ids(body), "created_to is exclusive")

    def test_the_creation_range_is_pushed_down_to_the_query(self):
        self.ok(created_from="2026-05-03")
        queries = [args for call, args in self.dynamo.calls if call == "query"]
        self.assertTrue(queries and all(q["FilterExpression"] for q in queries))
        self.dynamo.calls.clear()
        self.ok()
        self.assertTrue(all(args["FilterExpression"] is None for call, args in self.dynamo.calls if call == "query"))

    def test_an_empty_range_is_refused(self):
        status, body = self.browse(created_from="2026-05-05", created_to="2026-05-05")
        self.assertEqual((status, body["error"]), (400, "bad_query"))
        self.assertIn("created_to", body["message"])

    def test_filter_by_name_ignores_case(self):
        self.assertEqual(set(self.ids(self.ok(name="HARBOUR"))), {self.video["asset_id"], self.image["asset_id"]})

    def test_filter_by_renditions_held(self):
        video_kinds = sorted(portal_env.standard_renditions("video"))
        for kind in video_kinds:
            holders = {r["asset_id"] for r in (self.video, self.image, self.audio)
                       if kind in portal_env.standard_renditions(r["media_type"])}
            self.assertEqual(set(self.ids(self.ok(has=kind))), holders, kind)
        self.assertEqual(self.ids(self.ok(has=",".join(video_kinds))), [self.video["asset_id"]])

    def test_has_names_kinds_in_service_only(self):
        status, body = self.browse(has="no-such-kind")
        self.assertEqual((status, body["error"]), (400, "bad_query"))
        some = self.profiles.kinds()[0]
        self.profiles.retire(some)
        self.handler = portal_env.load()
        status, body = self.browse(has=some)
        self.assertEqual((status, body["error"]), (400, "bad_query"))
        self.assertIn("no longer available", body["message"])

    def test_facets_count_with_every_filter_but_their_own(self):
        body = self.ok(media="video")
        self.assertEqual(body["facets"]["media_type"], {"audio": 1, "image": 1, "video": 3})
        self.assertEqual(body["facets"]["state"], {"failed": 1, "ready": 1, "uploaded": 1})
        self.assertEqual(body["total"], 3)
        for kind, count in body["facets"]["renditions"].items():
            self.assertEqual(count, 1, kind)

    def test_facets_can_be_left_out(self):
        self.assertNotIn("facets", self.ok(facets="false"))

    def test_a_failed_asset_says_why(self):
        line = next(a for a in self.ok(state="failed")["assets"])
        self.assertEqual(line["status"], "failed")
        self.assertEqual(line["failure"]["reason"], "unsupported_container")
        self.assertTrue(line["failure"]["message"])

    def test_a_listing_line(self):
        line = next(a for a in self.ok()["assets"] if a["asset_id"] == self.video["asset_id"])
        self.assertEqual(line["original_name"], "Harbour Dawn.mov")
        self.assertEqual(line["renditions"], sorted(portal_env.standard_renditions("video")))
        self.assertEqual(line["created"], "2026-05-02T00:00:00Z")
        self.assertEqual(line["status"], "ready")
        for hidden in ("original_key", "metadata", "rendition_sizes", "tenant_id"):
            self.assertNotIn(hidden, line)
        self.assertFalse(any(name.endswith("_key") for name in line))

    def test_an_upload_not_yet_inspected_has_no_size_and_sorts_last_by_size(self):
        for order in ("desc", "asc"):
            ids = self.ids(self.ok(sort="size", order=order))
            self.assertEqual(ids[-1], self.incoming["asset_id"], order)
        self.assertEqual(self.ids(self.ok(sort="size", order="asc"))[:2], [self.failed["asset_id"], self.image["asset_id"]])
        self.assertEqual(self.ids(self.ok(sort="size"))[0], self.video["asset_id"])

    def test_sort_by_name(self):
        names = [a["original_name"] for a in self.ok(sort="name", order="asc")["assets"]]
        self.assertEqual(names, sorted(names, key=str.casefold))

    def test_unknown_parameters_and_bad_values(self):
        for query in ({"colour": "red"}, {"sort": "colour"}, {"order": "sideways"}, {"limit": "0"}, {"limit": "500"},
                      {"media": "film"}, {"created_from": "last tuesday"}, {"state": "ready,lost"}):
            status, body = self.browse(**query)
            self.assertEqual((status, body["error"]), (400, "bad_query"), query)


class Reading(BrowseCase):
    def test_a_listing_never_reads_metadata(self):
        portal_env.asset(self.dynamo, metadata={"notes": "x" * 50_000}, renditions=portal_env.standard_renditions("video"))
        body = self.ok()
        self.assertEqual(body["total"], 1)
        projections = self.dynamo.projections()
        self.assertTrue(projections)
        for projected in projections:
            self.assertIsNotNone(projected, "a listing read whole records")
            self.assertNotIn("metadata", projected)

    def test_the_projection_holds_the_catalog_field_of_every_kind_in_service(self):
        self.ok()
        projected = self.dynamo.projections()[-1]
        for kind in self.profiles.kinds():
            self.assertIn(self.profiles.profile(kind)["catalog_field"], projected, kind)

    def test_a_kind_added_to_profiles_is_listed_with_no_code_change(self):
        self.profiles.add("proxy", applies_to=("video",), content_type="video/mp4", filename="proxy.mp4")
        self.handler = portal_env.load()
        record = portal_env.asset(self.dynamo, renditions=dict(portal_env.standard_renditions("video"), proxy=777))
        line = self.ok()["assets"][0]
        self.assertEqual(line["asset_id"], record["asset_id"])
        self.assertIn("proxy", line["renditions"])
        self.assertEqual(self.ok(has="proxy")["total"], 1)
        self.assertEqual(self.ok()["facets"]["renditions"]["proxy"], 1)

    def test_a_kind_whose_profile_is_removed_is_no_longer_listed(self):
        record = portal_env.asset(self.dynamo, renditions=portal_env.standard_renditions("video"))
        gone = sorted(portal_env.standard_renditions("video"))[0]
        self.profiles.remove(gone)
        self.handler = portal_env.load()
        line = self.ok()["assets"][0]
        self.assertEqual(line["asset_id"], record["asset_id"])
        self.assertNotIn(gone, line["renditions"])
        self.assertNotIn(gone, self.ok()["facets"]["renditions"])


class Paging(BrowseCase):
    def setUp(self):
        super().setUp()
        self.records = [portal_env.asset(self.dynamo, created=EPOCH + (i // 3) * 60, size=1000 + (i % 4))
                        for i in range(23)]

    def test_pages_cover_the_listing_once_in_order(self):
        for sort in ("created", "updated", "name", "size"):
            for order in ("desc", "asc"):
                pages = self.all_pages(sort=sort, order=order, limit="4")
                whole = self.ids(self.ok(sort=sort, order=order, limit="200"))
                self.assertEqual(pages, whole, (sort, order))
                self.assertEqual(sorted(pages), sorted(r["asset_id"] for r in self.records), (sort, order))

    def test_ties_are_broken_by_asset_id_the_same_way_every_time(self):
        first = self.ids(self.ok(limit="200"))
        second = self.ids(self.ok(limit="200"))
        self.assertEqual(first, second)
        same_second = [r["asset_id"] for r in self.records if r["created_at"] == EPOCH]
        positions = [first.index(i) for i in sorted(same_second, reverse=True)]
        self.assertEqual(positions, sorted(positions))

    def test_an_upload_between_pages_neither_repeats_nor_hides_an_entry(self):
        body = self.ok(limit="5", sort="created", order="asc")
        portal_env.asset(self.dynamo, created=EPOCH - DAY)      # sorts before everything already seen
        rest = self.all_pages(limit="5", sort="created", order="asc", cursor=body["next_cursor"])
        seen = self.ids(body) + rest
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), {r["asset_id"] for r in self.records})

    def test_a_cursor_only_continues_its_own_listing(self):
        token = self.ok(limit="5")["next_cursor"]
        for query in ({"sort": "name"}, {"order": "asc"}, {"media": "image"}, {"name": "clip"}):
            status, body = self.browse(limit="5", cursor=token, **query)
            self.assertEqual((status, body["error"]), (400, "bad_cursor"), query)
        status, body = self.browse(limit="9", cursor=token)
        self.assertEqual(status, 200, "a different page size is the same listing")

    def test_the_catalog_is_read_past_its_first_page(self):
        self.assertEqual(self.ok(limit="200")["total"], 23)
        self.assertGreater(len([c for c, _ in self.dynamo.calls if c == "query"]), 1)


class Activity(BrowseCase):
    def test_recent_changes_first_and_old_ones_left_out(self):
        now = int(time.time())
        old = portal_env.asset(self.dynamo, created=now - 20 * DAY, updated=now - 20 * DAY)
        changed = portal_env.asset(self.dynamo, created=now - 20 * DAY, updated=now - 3600)
        fresh = portal_env.asset(self.dynamo, created=now - 600, updated=now - 60)
        status, body = portal_env.call(self.handler, "GET", "/activity")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.ids(body), [fresh["asset_id"], changed["asset_id"]])
        self.assertNotIn(old["asset_id"], self.ids(body))
        self.assertNotIn("facets", body)
        self.assertEqual(body["since_time"][:4], time.strftime("%Y", time.gmtime(body["since"])))

    def test_since_is_bounded(self):
        status, body = portal_env.call(self.handler, "GET", "/activity", query={"since": "2001-01-01"})
        self.assertEqual((status, body["error"]), (400, "bad_query"))

    def test_later_pages_keep_the_first_pages_default(self):
        now = int(time.time())
        for i in range(7):
            portal_env.asset(self.dynamo, created=now - 3 * DAY, updated=now - 3600 * (i + 1))
        status, first = portal_env.call(self.handler, "GET", "/activity", query={"limit": "3"})
        self.assertEqual(status, 200, first)
        seen = self.ids(first)
        token = first["next_cursor"]
        while token:
            status, body = portal_env.call(self.handler, "GET", "/activity", query={"limit": "3", "cursor": token})
            self.assertEqual(status, 200, body)
            self.assertEqual(body["since"], first["since"])
            seen += self.ids(body)
            token = body["next_cursor"]
        self.assertEqual(len(seen), 7)

    def test_a_deleted_asset_is_not_activity(self):
        now = int(time.time())
        portal_env.asset(self.dynamo, state="deleted", created=now - 600, updated=now - 60)
        self.assertEqual(portal_env.call(self.handler, "GET", "/activity")[1]["assets"], [])


class Tenancy(BrowseCase):
    def test_no_tenant_header(self):
        status, body = portal_env.call(self.handler, "GET", "/assets", tenant=None)
        self.assertEqual((status, body["error"]), (401, "tenant_required"))

    def test_an_unknown_tenant(self):
        status, body = portal_env.call(self.handler, "GET", "/assets", tenant="t-devnobody")
        self.assertEqual((status, body["error"]), (404, "unknown_tenant"))

    def test_every_answer_is_private_and_carries_the_request_id(self):
        response = portal_env.raw(self.handler, "GET", "/assets")
        self.assertEqual(response["headers"]["Cache-Control"], "private, no-store")
        self.assertEqual(response["headers"]["X-Request-Id"], portal_env.Context.aws_request_id)
        error = portal_env.raw(self.handler, "GET", "/assets", tenant=None)
        self.assertEqual(error["headers"]["Cache-Control"], "private, no-store")


if __name__ == "__main__":
    unittest.main()
