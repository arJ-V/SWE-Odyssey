"""The tenant's own account in the portal: `GET /tenant`, `GET /usage`, `GET /kinds`."""

from __future__ import annotations

import unittest

from tests.portal import portal_env


class AccountCase(unittest.TestCase):
    def setUp(self):
        self.dynamo = portal_env.install()
        self.profiles = portal_env.Profiles()
        self.handler = portal_env.load()

    def tearDown(self):
        portal_env.unload()
        portal_env.uninstall()
        self.profiles.close()

    def ok(self, path: str, **kwargs) -> dict:
        status, body = portal_env.get(self.handler, path, **kwargs)
        self.assertEqual(status, 200, body)
        return body


class Tenant(AccountCase):
    def test_what_the_customer_bought_and_nothing_of_account_managements(self):
        portal_env.tenant(self.dynamo, plan="studio", quota_bytes=5 << 30,
                          contract={"signed": "2026-01-15", "clauses": {"example_clause": "agreed wording"}},
                          kms_alias="alias/mv-tenant-devportal",
                          watermark={"bucket": "mv-branding", "key": "(an image)"})
        view = self.ok("/tenant")
        self.assertEqual(view["tenant_id"], portal_env.TENANT)
        self.assertEqual((view["plan"], view["quota_bytes"]), ("studio", 5 << 30))
        self.assertIn("created", view)
        for private in ("contract", "kms_alias", "watermark", "used_bytes"):
            self.assertNotIn(private, view)
        self.assertNotIn("agreed wording", str(view))

    def test_no_parameters(self):
        portal_env.tenant(self.dynamo)
        status, body = portal_env.get(self.handler, "/tenant", query={"fields": "all"})
        self.assertEqual((status, body["error"]), (400, "bad_query"))


class Usage(AccountCase):
    def test_the_figure_is_the_records_with_its_basis(self):
        portal_env.tenant(self.dynamo, used_bytes=3 << 20, quota_bytes=12 << 20)
        page = self.ok("/usage")
        self.assertEqual((page["used_bytes"], page["quota_bytes"]), (3 << 20, 12 << 20))
        self.assertEqual(page["basis"], "usage_report")
        self.assertTrue(page["basis_note"])
        self.assertEqual(page["percent_used"], 25.0)
        self.assertEqual(page["remaining_bytes"], 9 << 20)
        self.assertFalse(page["near_quota"])
        self.assertFalse(page["over_quota"])

    def test_the_portal_does_not_add_up_storage(self):
        portal_env.tenant(self.dynamo, used_bytes=1234)
        for _ in range(3):
            portal_env.asset(self.dynamo, size=1_000_000, renditions=portal_env.standard_renditions("video"))
        page = self.ok("/usage")
        self.assertEqual(page["used_bytes"], 1234, "usage is the record's figure, whatever the records hold")
        self.assertEqual(page["library"]["assets"], 3)

    def test_near_and_over_the_quota(self):
        portal_env.tenant(self.dynamo, used_bytes=95, quota_bytes=100)
        page = self.ok("/usage")
        self.assertTrue(page["near_quota"])
        self.assertFalse(page["over_quota"])
        portal_env.tenant(self.dynamo, used_bytes=120, quota_bytes=100)
        page = self.ok("/usage")
        self.assertTrue(page["over_quota"])
        self.assertEqual(page["remaining_bytes"], 0)

    def test_a_tenant_without_a_quota_or_a_figure(self):
        record = portal_env.tenant(self.dynamo)
        self.dynamo.put_plain("tenants", {k: v for k, v in record.items() if k not in ("quota_bytes", "used_bytes")})
        page = self.ok("/usage")
        self.assertIsNone(page["used_bytes"])
        self.assertIsNone(page["quota_bytes"])
        self.assertNotIn("percent_used", page)

    def test_the_library_in_counts_leaves_out_what_was_deleted(self):
        portal_env.tenant(self.dynamo)
        portal_env.tenant(self.dynamo, portal_env.OTHER)
        portal_env.asset(self.dynamo, media="video")
        portal_env.asset(self.dynamo, media="image", state="failed", failure_reason="empty")
        portal_env.asset(self.dynamo, media="audio", state="rendering")
        portal_env.asset(self.dynamo, media="video", state="deleted")
        portal_env.asset(self.dynamo, portal_env.OTHER, media="video")
        library = self.ok("/usage")["library"]
        self.assertEqual(library, {"assets": 3, "by_state": {"failed": 1, "ready": 1, "rendering": 1},
                                   "by_media_type": {"audio": 1, "image": 1, "video": 1}})

    def test_the_counts_can_be_left_out(self):
        portal_env.tenant(self.dynamo)
        self.dynamo.calls.clear()
        page = self.ok("/usage", query={"library": "false"})
        self.assertNotIn("library", page)
        self.assertFalse([c for c, _ in self.dynamo.calls if c == "query"])


class Kinds(AccountCase):
    def test_the_kinds_are_the_profiles(self):
        portal_env.tenant(self.dynamo)
        body = self.ok("/kinds")
        self.assertEqual([k["kind"] for k in body["kinds"]], self.profiles.kinds())
        self.assertEqual(body["retired"], self.profiles.retired())
        for entry in body["kinds"]:
            profile = self.profiles.profile(entry["kind"])
            self.assertEqual(entry["content_type"], profile["content_type"])
            self.assertEqual(entry["applies_to"], profile["applies_to"])
            self.assertEqual(set(entry), {"kind", "content_type", "applies_to", "filename"},
                             "the handler, bucket and params are not a client's business")

    def test_added_and_retired_kinds(self):
        portal_env.tenant(self.dynamo)
        self.profiles.add("proxy", applies_to=("video", "image"), content_type="video/mp4")
        retired = self.profiles.kinds()[0]
        self.profiles.retire(retired)
        self.handler = portal_env.load()
        body = self.ok("/kinds")
        listed = [k["kind"] for k in body["kinds"]]
        self.assertIn("proxy", listed)
        self.assertNotIn(retired, listed)
        self.assertIn(retired, body["retired"])
        self.assertEqual(body["retired"], self.profiles.retired())


if __name__ == "__main__":
    unittest.main()
