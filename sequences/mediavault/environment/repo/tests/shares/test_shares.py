"""Share links: the owner's routes on the PortalAPI and the partner's on the ShareAPI, with the real
delivery function behind them.

What matters most: a share stops working while its asset is deleted and works again when it is
restored (nothing about the share changes); the table never holds a token; what a partner gets is
what delivery gives the owner; kinds come from profiles/, not from a list.
"""

from __future__ import annotations

import unittest
from unittest import mock

from tests.shares import shares_env
from tests.shares.shares_env import OTHER, TENANT, answer, request


class SharesTest(unittest.TestCase):
    def setUp(self):
        self.stack = shares_env.Stack("shares")
        self.stack.tenant(TENANT)
        self.stack.tenant(OTHER)
        self.video = shares_env.asset(TENANT)
        self.stack.store(self.video)
        import rules
        self.rules = rules

    def tearDown(self):
        self.stack.close()

    # helpers
    def owner(self, method, resource, asset_id, *, body=None, tenant=TENANT, share=None):
        params = {"id": asset_id, **({"share": share} if share else {})}
        return answer(self.stack.handler.handler(request(method, resource, params=params, tenant=tenant, body=body), None))

    def create(self, asset_id=None, **body):
        return self.owner("POST", "/assets/{id}/shares", asset_id or self.video["asset_id"], body=body)

    def partner(self, token, kind=None):
        resource = "/s/{token}/{kind}" if kind else "/s/{token}"
        params = {"token": token, **({"kind": kind} if kind else {})}
        return answer(self.stack.handler.handler(request("GET", resource, params=params, tenant=None), None))


class OwnerRoutes(SharesTest):
    def test_create_answers_the_token_once_and_stores_only_its_hash(self):
        status, body, _ = self.create(expires_in=3600, label="for the agency")
        self.assertEqual(status, 201)
        self.assertTrue(body["url"].endswith("/s/" + body["token"]))
        self.assertEqual(body["expires_at"] - body["created_at"], 3600)
        (item,) = self.stack.dynamo.plain("shares")
        self.assertNotIn(body["token"], repr(item))
        _, listing, _ = self.owner("GET", "/assets/{id}/shares", self.video["asset_id"])
        self.assertEqual([s["share_id"] for s in listing["shares"]], [body["share_id"]])
        self.assertNotIn(body["token"], repr(listing))

    def test_defaults_and_limits(self):
        _, body, _ = self.create()
        self.assertEqual(body["expires_at"] - body["created_at"], self.rules.DEFAULT_LIFETIME)
        self.assertIsNone(body["kinds"])
        for bad in ({"expires_in": 10}, {"expires_in": self.rules.MAX_LIFETIME + 1}, {"expires_in": "3600"},
                    {"kinds": []}, {"label": "x" * 201}, {"color": "red"}):
            status, err, _ = self.create(**bad)
            self.assertEqual((status, err["error"]), (400, "bad_request"), bad)
        status, err, _ = self.create(kinds=["no_such_kind"])
        self.assertEqual((status, err["error"]), (400, "unknown_kind"))

    def test_at_most_max_active_shares_per_asset(self):
        with mock.patch.object(self.rules, "MAX_ACTIVE", 2):
            self.create()
            _, second, _ = self.create()
            self.assertEqual(self.create()[0], 409)
            self.owner("DELETE", "/assets/{id}/shares/{share}", self.video["asset_id"], share=second["share_id"])
            self.assertEqual(self.create()[0], 201)

    def test_hidden_and_foreign_assets_are_not_found(self):
        self.assertEqual(self.owner("POST", "/assets/{id}/shares", self.video["asset_id"], body={}, tenant=OTHER)[0], 404)
        self.stack.set_state(self.video, "deleted")
        status, err, _ = self.create()
        self.assertEqual((status, err["error"]), (404, "not_found"))
        self.assertEqual(self.owner("GET", "/assets/{id}/shares", "ast-none")[0], 404)
        self.assertEqual(self.owner("GET", "/assets/{id}/shares", self.video["asset_id"], tenant="t-devnobody")[1]["error"],
                         "unknown_tenant")

    def test_revoke_is_idempotent_and_named_by_share_id(self):
        _, body, _ = self.create()
        status, first, _ = self.owner("DELETE", "/assets/{id}/shares/{share}", self.video["asset_id"], share=body["share_id"])
        self.assertEqual((status, first["status"]), (200, "revoked"))
        status, again, _ = self.owner("DELETE", "/assets/{id}/shares/{share}", self.video["asset_id"], share=body["share_id"])
        self.assertEqual((status, again["revoked_at"]), (200, first["revoked_at"]))
        self.assertEqual(self.owner("DELETE", "/assets/{id}/shares/{share}", self.video["asset_id"], share="shr-0")[0], 404)


class PartnerRoutes(SharesTest):
    def test_show_lists_the_assets_files_from_the_registry(self):
        _, body, _ = self.create()
        status, view, headers = self.partner(body["token"])
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        kinds = [f["kind"] for f in view["files"]]
        self.assertEqual(kinds, sorted(self.stack.profiles.kinds()))      # every rendition, no original
        self.assertNotIn("tenant_id", repr(view))
        self.assertNotIn(TENANT, repr(view))
        field = self.stack.profiles.add("captions_test", applies_to=("video",), content_type="text/vtt")
        self.stack.store(dict(self.video, **{field: "x"}))
        self.assertIn("captions_test", [f["kind"] for f in self.partner(body["token"])[1]["files"]])

    def test_a_file_is_what_delivery_gives_the_owner(self):
        _, body, _ = self.create()
        kind = self.stack.profiles.kinds()[0]
        status, link, headers = self.partner(body["token"], kind)
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], link["url"])
        event = self.stack.delivered[-1]
        self.assertEqual(event["headers"]["X-Tenant-Id"], TENANT)
        self.assertEqual(event["pathParameters"], {"id": self.video["asset_id"], "kind": kind})
        self.assertEqual(self.owner("GET", "/assets/{id}/shares", self.video["asset_id"])[1]["shares"][0]["uses"], 1)

    def test_kinds_named_on_the_share_bound_it(self):
        _, body, _ = self.create(kinds=["original"])
        self.assertEqual([f["kind"] for f in self.partner(body["token"])[1]["files"]], ["original"])
        self.assertEqual(self.partner(body["token"], "original")[0], 302)
        status, err, _ = self.partner(body["token"], self.stack.profiles.kinds()[0])
        self.assertEqual((status, err["error"]), (404, "not_shared"))
        _, unnamed, _ = self.create()
        self.assertEqual(self.partner(unnamed["token"], "original")[1]["error"], "not_shared")

    def test_deleted_asset_stops_the_share_and_restore_brings_it_back(self):
        _, body, _ = self.create()
        kind = self.stack.profiles.kinds()[0]
        self.assertEqual(self.partner(body["token"], kind)[0], 302)
        deleted = self.stack.set_state(self.video, "deleted")
        for answer_ in (self.partner(body["token"]), self.partner(body["token"], kind)):
            self.assertEqual((answer_[0], answer_[1]["error"]), (404, "not_found"))
        self.stack.set_state(deleted, "ready")
        self.assertEqual(self.partner(body["token"], kind)[0], 302)
        self.stack.dynamo.remove_plain("assets", TENANT, self.video["asset_id"])     # purged
        self.assertEqual(self.partner(body["token"], kind)[0], 404)

    def test_expired_revoked_and_unknown_tokens(self):
        _, body, _ = self.create(expires_in=300)
        with mock.patch.object(self.rules, "now", return_value=body["expires_at"]):
            self.assertEqual(self.partner(body["token"])[:2], (410, {"error": "expired", "message": "the share is expired"}))
        self.owner("DELETE", "/assets/{id}/shares/{share}", self.video["asset_id"], share=body["share_id"])
        self.assertEqual(self.partner(body["token"])[1]["error"], "revoked")
        for token in ("x" * 32, "not a token", ""):
            self.assertEqual(self.partner(token)[0], 404)

    def test_delivery_answers_pass_through(self):
        _, body, _ = self.create()
        kind = self.stack.profiles.kinds()[0]
        self.stack.set_state(self.video, "rendering")
        status, err, _ = self.partner(body["token"], kind)
        self.assertEqual((status, err["error"]), (409, "not_ready"))
        record = dict(self.video, state="ready")
        record.pop(self.stack.profiles.field(kind))
        self.stack.store(record)
        self.assertEqual(self.partner(body["token"], kind)[1]["error"], "rendition_not_found")
        self.assertEqual(self.owner("GET", "/assets/{id}/shares", self.video["asset_id"])[1]["shares"][0]["uses"], 0)

    def test_delivery_unreachable_is_502(self):
        _, body, _ = self.create()
        self.stack.fake.lam.functions["mv-deliver"] = lambda event: 1 / 0
        status, err, _ = self.partner(body["token"], self.stack.profiles.kinds()[0])
        self.assertEqual((status, err["error"]), (502, "origin_unavailable"))


if __name__ == "__main__":
    unittest.main()
