"""AdminAPI key routes: a tenant's own key is registered, never created, and never changed here."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.console import console_env  # noqa: E402
from tests.console.console_env import call  # noqa: E402

KEY = "/tenants/{id}/key"


class Keys(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        self.api = console_env.load_admin()
        console_env.tenant(self.dynamo, "t-acme")
        console_env.tenant(self.dynamo, "t-keyed", kms_alias="alias/mv-tenant-keyed")
        console_env.tenant(self.dynamo, "t-busy")
        self.dynamo.put_plain("assets", {"tenant_id": "t-busy", "asset_id": "ast-00000000000000000001"})
        self.kms.add("alias/mv-tenant-acme", "1111")
        self.kms.add("alias/mv-tenant-keyed", "2222")
        self.kms.add("alias/mv-tenant-off", "3333", state="Disabled")
        self.kms.add("alias/mv-tenant-sign", "4444", usage="SIGN_VERIFY", spec="RSA_2048")
        self.kms.add("alias/mv-tenant-busy", "5555")

    def tearDown(self):
        console_env.unload()
        console_env.uninstall()

    def alias(self, tenant_id):
        return next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == tenant_id).get("kms_alias")

    def register(self, tenant_id, alias):
        return call(self.api, "PUT", KEY, params={"id": tenant_id}, body={"alias": alias, "reason": "contract signed"})

    def test_register(self):
        status, body = self.register("t-acme", "alias/mv-tenant-acme")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.alias("t-acme"), "alias/mv-tenant-acme")
        [entry] = [e for e in self.dynamo.items("audit") if e["subject"] == "tenant:t-acme"]
        self.assertEqual(entry["action"], "key.register")

    def test_the_console_never_creates_a_key(self):
        status, body = self.register("t-acme", "alias/mv-tenant-nothere")
        self.assertEqual((status, body["error"]), (404, "unknown_key"))
        self.assertNotIn("alias/mv-tenant-nothere", self.kms.keys)
        self.assertIsNone(self.alias("t-acme"))

    def test_unusable_keys(self):
        for alias, code in (("alias/mv-tenant-off", "key_not_enabled"), ("alias/mv-tenant-sign", "key_not_usable")):
            status, body = self.register("t-acme", alias)
            self.assertEqual((status, body["error"]), (409, code), alias)
        for alias in ("alias/mv-content", "alias/other", "mv-tenant-acme"):
            status, body = self.register("t-acme", alias)
            self.assertEqual((status, body["error"]), (400, "bad_alias"), alias)

    def test_one_key_one_tenant(self):
        status, body = self.register("t-acme", "alias/mv-tenant-keyed")
        self.assertEqual((status, body["error"]), (409, "key_in_use"))

    def test_registered_key_is_not_changed(self):
        status, body = self.register("t-keyed", "alias/mv-tenant-acme")
        self.assertEqual((status, body["error"]), (409, "key_already_registered"))
        status, body = self.register("t-keyed", "alias/mv-tenant-keyed")
        self.assertEqual((status, body.get("unchanged")), (200, True))
        self.assertEqual(self.alias("t-keyed"), "alias/mv-tenant-keyed")

    def test_not_after_the_first_upload(self):
        status, body = self.register("t-busy", "alias/mv-tenant-busy")
        self.assertEqual((status, body["error"]), (409, "tenant_has_assets"))

    def test_list_and_show(self):
        status, body = call(self.api, "GET", "/keys")
        self.assertEqual([(k["tenant_id"], k["key_id"], k["key_state"]) for k in body["keys"]],
                         [("t-keyed", "2222", "Enabled")])
        status, body = call(self.api, "GET", KEY, params={"id": "t-acme"})
        self.assertEqual((body["kms_alias"], body["key"]), (None, None))
        del self.kms.keys["alias/mv-tenant-keyed"]
        status, body = call(self.api, "GET", KEY, params={"id": "t-keyed"})
        self.assertEqual(body["key"]["found"], False)


if __name__ == "__main__":
    unittest.main()
