"""AdminAPI watermark routes: images stored by content, the record the only pointer, followed wherever
it points."""

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.console import console_env  # noqa: E402
from tests.console.console_env import b64, call, png  # noqa: E402

IMAGES = "/tenants/{id}/watermark/images"
MARK = "/tenants/{id}/watermark"
RED, BLUE = png((200, 20, 20)), png((20, 20, 200))


class Watermarks(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        self.api = console_env.load_admin()
        self.branding = console_env.admin_module("branding")
        console_env.tenant(self.dynamo, "t-acme")
        console_env.tenant(self.dynamo, "t-keyed", kms_alias="alias/mv-tenant-keyed")

    def tearDown(self):
        console_env.unload()
        console_env.uninstall()

    def record(self, tenant_id="t-acme"):
        return next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == tenant_id)

    def upload(self, tenant_id, data, **extra):
        return call(self.api, "POST", IMAGES, params={"id": tenant_id},
                    body=dict({"content_type": "image/png", "data": b64(data), "reason": "new branding"}, **extra))

    def test_upload_is_by_content(self):
        status, first = self.upload("t-acme", RED)
        self.assertEqual(status, 201, first)
        self.assertEqual(first["image"]["sha256"], hashlib.sha256(RED).hexdigest())
        self.assertFalse(first["image"]["reused"])
        status, again = self.upload("t-acme", RED)
        self.assertTrue(again["image"]["reused"])
        self.assertEqual(len([c for c in self.s3.calls if c[0] == "put_object"]), 1)
        self.assertNotIn("watermark", self.record())

    def test_upload_of_a_tenant_with_its_own_key_is_under_it(self):
        self.upload("t-keyed", RED)
        [put] = [c[1] for c in self.s3.calls if c[0] == "put_object"]
        self.assertEqual((put["ServerSideEncryption"], put["SSEKMSKeyId"]), ("aws:kms", "alias/mv-tenant-keyed"))
        self.upload("t-acme", RED)
        put = [c[1] for c in self.s3.calls if c[0] == "put_object"][-1]
        self.assertNotIn("SSEKMSKeyId", put)

    def test_only_images(self):
        for data, content_type in ((b"GIF89a....", "image/gif"), (b"not a png", "image/png"), (b"", "image/png"),
                                   (RED, "image/jpeg"), (b"\x89PNG\r\n\x1a\n" + b"0" * (512 * 1024), "image/png")):
            status, body = call(self.api, "POST", IMAGES, params={"id": "t-acme"},
                                body={"content_type": content_type, "data": b64(data), "reason": "trying"})
            self.assertEqual((status, body["error"]), (400, "bad_image"), content_type)
        status, body = call(self.api, "POST", IMAGES, params={"id": "t-acme"},
                            body={"content_type": "image/png", "data": "not base64!", "reason": "trying"})
        self.assertEqual((status, body["error"]), (400, "bad_image"))

    def test_upload_and_use(self):
        status, body = self.upload("t-acme", RED, use=True, expect=None)
        self.assertEqual(status, 201, body)
        self.assertEqual(self.record()["watermark"],
                         {"bucket": self.branding.BUCKET, "key": body["image"]["key"]})
        status, shown = call(self.api, "GET", MARK, params={"id": "t-acme"})
        self.assertTrue(shown["held"])
        self.assertEqual(shown["image"]["sha256"], hashlib.sha256(RED).hexdigest())

    def test_use_a_stored_image_and_go_back(self):
        self.upload("t-acme", RED, use=True)
        self.upload("t-acme", BLUE)
        blue = hashlib.sha256(BLUE).hexdigest()
        status, body = call(self.api, "PUT", MARK, params={"id": "t-acme"}, body={"sha256": blue, "reason": "rebrand"})
        self.assertEqual(status, 200, body)
        self.assertTrue(self.record()["watermark"]["key"].endswith(f"{blue}.png"))
        status, listed = call(self.api, "GET", IMAGES, params={"id": "t-acme"})
        self.assertEqual([(i["sha256"], i["in_use"]) for i in listed["images"]],
                         [(hashlib.sha256(RED).hexdigest(), False), (blue, True)])
        red = hashlib.sha256(RED).hexdigest()
        status, _ = call(self.api, "PUT", MARK, params={"id": "t-acme"}, body={"sha256": red, "reason": "back to red"})
        self.assertTrue(self.record()["watermark"]["key"].endswith(f"{red}.png"))

    def test_use_needs_an_image_of_this_tenant(self):
        self.upload("t-keyed", RED)
        status, body = call(self.api, "PUT", MARK, params={"id": "t-acme"},
                            body={"sha256": hashlib.sha256(RED).hexdigest(), "reason": "borrowing"})
        self.assertEqual((status, body["error"]), (404, "unknown_image"))
        status, body = call(self.api, "PUT", MARK, params={"id": "t-acme"}, body={"sha256": "abc", "reason": "typo"})
        self.assertEqual((status, body["error"]), (400, "bad_sha256"))

    def test_the_view_follows_the_record(self):
        """Wherever the record points is where the watermark is: the console keeps no copy of it."""
        self.upload("t-acme", RED, use=True)
        self.s3.put_object(Bucket=self.branding.BUCKET, Key="moved/elsewhere.png", Body=BLUE, ContentType="image/png")
        self.dynamo.put_plain("tenants", dict(self.record(), watermark={"bucket": self.branding.BUCKET,
                                                                          "key": "moved/elsewhere.png"}))
        status, shown = call(self.api, "GET", MARK, params={"id": "t-acme"})
        self.assertEqual(shown["watermark"]["key"], "moved/elsewhere.png")
        self.assertEqual(shown["image"]["sha256"], hashlib.sha256(BLUE).hexdigest())

    def test_a_watermark_outside_the_store_is_shown_not_read(self):
        self.dynamo.put_plain("tenants", dict(self.record(), watermark={"bucket": "mv-elsewhere", "key": "brand.png"}))
        status, shown = call(self.api, "GET", MARK, params={"id": "t-acme"})
        self.assertEqual((status, shown["held"]), (200, False))
        self.assertNotIn("mv-elsewhere", self.s3.buckets_touched())

    def test_a_missing_image_is_reported(self):
        self.dynamo.put_plain("tenants", dict(self.record(), watermark={"bucket": self.branding.BUCKET, "key": "gone.png"}))
        status, shown = call(self.api, "GET", MARK, params={"id": "t-acme"})
        self.assertEqual(shown["image"], {"readable": False, "error": "missing"})

    def test_clear(self):
        self.upload("t-acme", RED, use=True)
        status, body = call(self.api, "DELETE", MARK, params={"id": "t-acme"}, body={"reason": "customer asked"})
        self.assertEqual(status, 200, body)
        self.assertNotIn("watermark", self.record())
        status, body = call(self.api, "DELETE", MARK, params={"id": "t-acme"}, body={"reason": "again"})
        self.assertEqual(body.get("unchanged"), True)

    def test_audit_shows_store_and_use(self):
        self.upload("t-acme", RED, use=True)
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-acme"})
        self.assertEqual([e["action"] for e in body["entries"]], ["watermark.use", "watermark.image.store"])
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-acme"},
                            query={"attribute": "watermark"})
        self.assertEqual([e["action"] for e in body["entries"]], ["watermark.use"])

    def test_names(self):
        name = self.branding.image_name("t-acme", "a" * 64, "image/jpeg")
        self.assertEqual(self.branding.parse(name), {"tenant_id": "t-acme", "sha256": "a" * 64,
                                                     "content_type": "image/jpeg"})
        self.assertTrue(name.startswith(self.branding.tenant_images("t-acme")))
        self.assertIsNone(self.branding.parse("other/t-acme/x.png"))


if __name__ == "__main__":
    unittest.main()
