"""The portal's request plumbing on its own: query parameters, times and cursors."""

from __future__ import annotations

import unittest

from common import http
from tests.portal import portal_env


class PortalModules(unittest.TestCase):
    def setUp(self):
        portal_env.install()
        portal_env.load()
        self.params = portal_env.module("params")
        self.dates = portal_env.module("dates")
        self.cursor = portal_env.module("cursor")

    def tearDown(self):
        portal_env.unload()
        portal_env.uninstall()

    def query(self, **values):
        return self.params.Query.of(portal_env.event("GET", "/assets", query=values))

    def refused(self, call, code="bad_query") -> http.ApiError:
        with self.assertRaises(http.ApiError) as caught:
            call()
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        self.assertEqual(caught.exception.status, 400)
        return caught.exception


class QueryParameters(PortalModules):
    def test_repeated_and_comma_separated_values_mean_the_same(self):
        repeated = self.query(state=["ready", "partial"]).words("state")
        commas = self.query(state="ready,partial").words("state")
        mixed = self.query(state=["ready,partial", "ready"]).words("state")
        self.assertEqual(repeated, ["ready", "partial"])
        self.assertEqual(commas, repeated)
        self.assertEqual(mixed, repeated)

    def test_a_parameter_the_route_does_not_take_is_refused_by_name(self):
        error = self.refused(lambda: self.query(stat="ready").only("state", "media"))
        self.assertIn("stat", error.message)
        self.assertIn("state, media", error.message)

    def test_no_parameters_at_all_is_fine_for_a_route_that_takes_none(self):
        self.assertEqual(self.query().only().values, {})
        self.refused(lambda: self.query(limit="5").only())

    def test_single_value_parameters_refuse_repetition(self):
        self.refused(lambda: self.query(sort=["name", "size"]).text("sort"))

    def test_choice_and_choices(self):
        self.assertEqual(self.query().choice("order", ("desc", "asc"), "desc"), "desc")
        self.assertEqual(self.query(order="asc").choice("order", ("desc", "asc"), "desc"), "asc")
        self.refused(lambda: self.query(order="up").choice("order", ("desc", "asc"), "desc"))
        self.refused(lambda: self.query(media="video,film").choices("media", ("video", "image", "audio")))

    def test_integers_are_bounded_and_whole(self):
        self.assertEqual(self.query().integer("limit", 50, low=1, high=200), 50)
        self.assertEqual(self.query(limit="200").integer("limit", 50, low=1, high=200), 200)
        for value in ("0", "201", "-3", "2.5", "ten", "1e2"):
            self.refused(lambda: self.query(limit=value).integer("limit", 50, low=1, high=200))

    def test_flags(self):
        for text, expected in (("true", True), ("1", True), ("yes", True), ("false", False), ("0", False), ("NO", False)):
            self.assertIs(self.query(facets=text).flag("facets", True), expected)
        self.assertTrue(self.query().flag("facets", True))
        self.refused(lambda: self.query(facets="maybe").flag("facets", True))

    def test_values_are_bounded_in_length_and_number(self):
        self.refused(lambda: self.query(name="x" * (self.params.MAX_VALUE + 1)).text("name"))
        many = ",".join(f"v{i}" for i in range(self.params.MAX_VALUES + 1))
        self.refused(lambda: self.query(has=many).words("has"))

    def test_an_empty_value_is_the_default(self):
        self.assertEqual(self.query(name="  ").text("name", "fallback"), "fallback")


class Times(PortalModules):
    def test_the_written_forms(self):
        midnight = 1777593600   # 2026-05-01T00:00:00Z
        self.assertEqual(self.dates.parse("t", "2026-05-01"), midnight)
        self.assertEqual(self.dates.parse("t", "2026-05-01T00:00:00Z"), midnight)
        self.assertEqual(self.dates.parse("t", "2026-05-01T00:00Z"), midnight)
        self.assertEqual(self.dates.parse("t", "2026-05-01T02:00:00+02:00"), midnight)
        self.assertEqual(self.dates.parse("t", "2026-04-30T19:00:00-0500"), midnight)
        self.assertEqual(self.dates.parse("t", "2026-05-01T00:00:00.250Z"), midnight)
        self.assertEqual(self.dates.parse("t", str(midnight)), midnight)

    def test_a_moment_without_an_offset_is_utc(self):
        self.assertEqual(self.dates.parse("t", "2026-05-01T00:00:00"), 1777593600)

    def test_impossible_and_unreadable_times_name_the_parameter(self):
        for text in ("2026-02-30", "2026-13-01", "yesterday", "2026-05-01T25:00:00Z", "2026-05-01T10:00:00+24:00",
                     "01/05/2026", "1777593600.5"):
            error = self.refused(lambda: self.dates.parse("created_from", text))
            self.assertIn("created_from", error.message)

    def test_times_outside_the_plausible_range_are_typos(self):
        self.refused(lambda: self.dates.parse("since", "1970-01-02"))
        self.refused(lambda: self.dates.parse("since", "2101-01-01"))

    def test_iso_text_and_stamping(self):
        self.assertEqual(self.dates.iso(1777593600), "2026-05-01T00:00:00Z")
        self.assertIsNone(self.dates.iso(None))
        view = self.dates.stamped({}, {"created_at": 1777593600, "probed_at": None}, "created_at", "probed_at")
        self.assertEqual(view, {"created_at": 1777593600, "created": "2026-05-01T00:00:00Z"})


class Cursors(PortalModules):
    def setUp(self):
        super().setUp()
        self.last = self.cursor.Position(1777593600, "ast-00000000000000000001")

    def test_a_cursor_round_trips_for_its_own_listing(self):
        token = self.cursor.encode("created", "desc", {"media": ["video"]}, self.last)
        self.assertEqual(self.cursor.decode(token, "created", "desc", {"media": ["video"]}), self.last)

    def test_the_filter_fingerprint_ignores_the_order_keys_were_given_in(self):
        token = self.cursor.encode("name", "asc", {"media": ["video"], "name": "dawn"}, self.last)
        self.cursor.decode(token, "name", "asc", {"name": "dawn", "media": ["video"]})

    def test_a_cursor_of_another_listing_is_refused(self):
        token = self.cursor.encode("created", "desc", {"media": ["video"]}, self.last)
        for sort, order, filters in (("name", "desc", {"media": ["video"]}), ("created", "asc", {"media": ["video"]}),
                                     ("created", "desc", {"media": ["image"]}), ("created", "desc", {})):
            self.refused(lambda: self.cursor.decode(token, sort, order, filters), "bad_cursor")

    def test_garbage_is_refused_as_a_cursor(self):
        for token in ("", "not-a-cursor", "e30", "W10", "x" * 2000, "eyJ2IjoyfQ"):
            self.refused(lambda: self.cursor.decode(token, "created", "desc", {}), "bad_cursor")

    def test_context_travels_with_the_cursor(self):
        token = self.cursor.encode("updated", "desc", {}, self.last, {"since": 1777000000})
        self.assertEqual(self.cursor.context(token), {"since": 1777000000})
        plain = self.cursor.encode("updated", "desc", {}, self.last)
        self.assertEqual(self.cursor.context(plain), {})


if __name__ == "__main__":
    unittest.main()
