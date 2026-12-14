"""AdminAPI tenant routes: create, rename, plan, quota; operators and reasons."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.console import console_env  # noqa: E402
from tests.console.console_env import call  # noqa: E402

MIB = 1024 * 1024


class Tenants(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        self.api = console_env.load_admin()
        console_env.tenant(self.dynamo, "t-acme", plan="team", quota_bytes=512 * MIB, used_bytes=300 * MIB)

    def tearDown(self):
        console_env.unload()
        console_env.uninstall()

    def stored(self, tenant_id="t-acme"):
        return next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == tenant_id)

    def test_operator_is_required(self):
        status, body = call(self.api, "GET", "/tenants", operator=None)
        self.assertEqual((status, body["error"]), (401, "operator_required"))
        status, body = call(self.api, "GET", "/tenants", operator="has spaces")
        self.assertEqual((status, body["error"]), (400, "bad_operator"))

    def test_reason_is_required_for_changes(self):
        for reason in (None, "", "  ", "ok", "two\nlines"):
            body = {"quota_bytes": 600 * MIB}
            if reason is not None:
                body["reason"] = reason
            status, answer = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"}, body=body)
            self.assertEqual(status, 400, reason)
            self.assertIn(answer["error"], ("reason_required", "bad_reason"))
        self.assertEqual(self.stored()["quota_bytes"], 512 * MIB)

    def test_create_takes_the_plan_default(self):
        status, body = call(self.api, "POST", "/tenants", body={
            "tenant_id": "t-newco", "name": "NewCo", "plan": "studio", "reason": "contract signed"})
        self.assertEqual(status, 201, body)
        record = self.stored("t-newco")
        self.assertEqual((record["plan"], record["quota_bytes"], record["used_bytes"]), ("studio", 8 * 1024 * MIB, 0))
        [entry] = [e for e in self.dynamo.items("audit") if e["subject"] == "tenant:t-newco"]
        self.assertEqual((entry["operator"], entry["action"]), ("ops.tester", "tenant.create"))

    def test_enterprise_needs_a_quota(self):
        status, body = call(self.api, "POST", "/tenants", body={
            "tenant_id": "t-bigco", "name": "BigCo", "plan": "enterprise", "reason": "contract signed"})
        self.assertEqual((status, body["error"]), (400, "quota_required"))
        status, _ = call(self.api, "POST", "/tenants", body={
            "tenant_id": "t-bigco", "name": "BigCo", "plan": "enterprise", "quota_bytes": 10 ** 12,
            "reason": "contract signed"})
        self.assertEqual(status, 201)

    def test_create_refuses_a_taken_id_and_bad_input(self):
        status, body = call(self.api, "POST", "/tenants", body={
            "tenant_id": "t-acme", "name": "Again", "plan": "team", "reason": "duplicate"})
        self.assertEqual((status, body["error"]), (409, "tenant_exists"))
        self.assertEqual(self.stored()["name"], "t-acme")
        for bad, code in (({"tenant_id": "acme"}, "bad_tenant_id"), ({"name": " padded"}, "bad_name"),
                          ({"plan": "gold"}, "unknown_plan"), ({"quota_bytes": -1}, "bad_quota"),
                          ({"quota_bytes": True}, "bad_quota")):
            body = dict({"tenant_id": "t-other", "name": "Other", "plan": "team", "reason": "trying"}, **bad)
            status, answer = call(self.api, "POST", "/tenants", body=body)
            self.assertEqual((status, answer["error"]), (400, code), bad)

    def test_quota_change_writes_quota_only(self):
        status, body = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"},
                            body={"quota_bytes": 1024 * MIB, "reason": "upsell"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["changed"], ["quota_bytes"])
        [request] = [c[1] for c in self.dynamo.calls if c[0] == "transact_write_items"]
        update = request["TransactItems"][0]["Update"]
        self.assertNotIn("used_bytes", update["ExpressionAttributeNames"].values())
        self.assertNotIn("used_bytes", update["UpdateExpression"])
        self.assertEqual(self.stored()["used_bytes"], 300 * MIB)

    def test_quota_below_usage_needs_saying_so(self):
        body = {"quota_bytes": 100 * MIB, "reason": "downgrade"}
        status, answer = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"}, body=body)
        self.assertEqual((status, answer["error"]), (409, "quota_below_usage"))
        status, _ = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"},
                         body=dict(body, allow_below_usage=True))
        self.assertEqual(status, 200)
        self.assertEqual(self.stored()["quota_bytes"], 100 * MIB)

    def test_stale_expectation_is_refused(self):
        status, answer = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"},
                              body={"quota_bytes": 900 * MIB, "reason": "upsell", "expect": 400 * MIB})
        self.assertEqual((status, answer["error"]), (409, "stale"))
        self.assertEqual(self.stored()["quota_bytes"], 512 * MIB)
        self.assertEqual(self.dynamo.items("audit"), [])

    def test_unchanged_writes_nothing(self):
        status, answer = call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"},
                              body={"quota_bytes": 512 * MIB, "reason": "no-op"})
        self.assertEqual((status, answer.get("unchanged")), (200, True))
        self.assertEqual(self.dynamo.items("audit"), [])

    def test_plan_change_keeps_quota_unless_asked(self):
        call(self.api, "PUT", "/tenants/{id}/plan", params={"id": "t-acme"}, body={"plan": "studio", "reason": "upgrade"})
        self.assertEqual((self.stored()["plan"], self.stored()["quota_bytes"]), ("studio", 512 * MIB))
        call(self.api, "PUT", "/tenants/{id}/plan", params={"id": "t-acme"},
             body={"plan": "team", "reason": "back to team"})
        status, body = call(self.api, "PUT", "/tenants/{id}/plan", params={"id": "t-acme"},
                            body={"plan": "studio", "apply_plan_quota": True, "reason": "upgrade with quota"})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body["changed"]), ["plan", "quota_bytes"])
        self.assertEqual(self.stored()["quota_bytes"], 8 * 1024 * MIB)
        status, body = call(self.api, "PUT", "/tenants/{id}/plan", params={"id": "t-acme"},
                            body={"plan": "enterprise", "apply_plan_quota": True, "reason": "enterprise deal"})
        self.assertEqual((status, body["error"]), (400, "no_plan_quota"))

    def test_rename_and_history(self):
        call(self.api, "PUT", "/tenants/{id}/name", params={"id": "t-acme"}, body={"name": "Acme Media", "reason": "rebrand"})
        call(self.api, "PUT", "/tenants/{id}/quota", params={"id": "t-acme"},
             body={"quota_bytes": 600 * MIB, "reason": "more room"})
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-acme"})
        self.assertEqual(status, 200)
        self.assertEqual([e["action"] for e in body["entries"]], ["tenant.quota", "tenant.rename"])
        status, body = call(self.api, "GET", "/tenants/{id}/history", params={"id": "t-acme"},
                            query={"attribute": "name"})
        self.assertEqual([e["changes"][0]["after"] for e in body["entries"]], [{"value": "Acme Media"}])
        status, body = call(self.api, "GET", "/audit", query={"operator": "ops.tester"})
        self.assertEqual(len(body["entries"]), 2)

    def test_list_and_show(self):
        status, body = call(self.api, "GET", "/tenants")
        self.assertEqual(status, 200)
        [row] = body["tenants"]
        self.assertEqual((row["tenant_id"], row["contract_clauses"], row["own_key"]), ("t-acme", 0, False))
        status, body = call(self.api, "GET", "/tenants/{id}", params={"id": "t-none"})
        self.assertEqual((status, body["error"]), (404, "unknown_tenant"))
        status, body = call(self.api, "GET", "/plans")
        self.assertEqual([p["name"] for p in body["plans"]], ["team", "studio", "enterprise"])

    def test_unknown_route(self):
        status, body = call(self.api, "PATCH", "/tenants/{id}", params={"id": "t-acme"}, body={})
        self.assertEqual((status, body["error"]), (404, "no_route"))


if __name__ == "__main__":
    unittest.main()
