"""The edge's component, role and documents agree with its function.

- EdgeAPI publishes exactly the route the function answers, which is the DeliveryAPI's route, and
  the component deploys after delivery (the edge asks mv-deliver).
- The role covers every call: the store, the `assets` stream, and invoking mv-deliver; nothing
  else, and no storage or keys (links come from the delivery function).
- The function names no rendition kind and decides nothing the delivery API decides.
- The runbook lists every operator action and the policy's numbers.
"""

from __future__ import annotations

import re
import sys
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "edge"


class Component(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("edge")
        self.handler = indexer_env.load("edge")

    def tearDown(self):
        indexer_env.unload("edge")

    def test_the_api_publishes_what_the_function_answers(self):
        self.assertEqual({(r["method"], r["path"]) for r in self.component.ROUTES}, set(self.handler.ROUTES))
        self.assertTrue(all(r["function"] == "mv-edge" for r in self.component.ROUTES))
        self.assertIsInstance(self.component.REVISION, int)

    def test_the_route_is_the_delivery_apis(self):
        delivery = statics.load_component("delivery_api")
        self.assertEqual({(r["method"], r["path"]) for r in self.component.ROUTES},
                         {(r["method"], r["path"]) for r in delivery.ROUTES})
        self.assertGreater(self.component.ORDER, delivery.ORDER)
        self.assertEqual(self.component.ORIGIN, delivery.FUNCTION)

    def test_deploy(self):
        support = sys.modules["support"]
        calls = []
        names = ("ensure_table", "ensure_function_role", "ensure_function", "ensure_rest_api", "publish_stage")
        saved = {n: getattr(support, n) for n in names}
        stream = type("S", (), {"ensure": staticmethod(lambda: "arn:stream"),
                                "ensure_consumer": staticmethod(lambda f, arn: calls.append(("consumer", f, arn)))})
        try:
            support.ensure_table = lambda name, key, **kw: calls.append(("table", name, key, kw))
            support.ensure_function_role = lambda role: calls.append(("role", role)) or "arn:role"
            support.ensure_function = lambda name, **kw: calls.append(("function", name, kw["environment"]))
            support.ensure_rest_api = lambda name, routes: calls.append(("api", name, len(routes))) or "api-1"
            support.publish_stage = lambda api_id, revision, stage: calls.append(("stage", revision, stage))
            self.component._assets_stream = lambda: stream
            self.component.deploy()
        finally:
            for name, value in saved.items():
                setattr(support, name, value)
        table = calls[0]
        self.assertEqual(table[:3], ("table", "edge_cache", "scope"))
        self.assertEqual(table[3]["ttl"], "expires_at")
        self.assertEqual(table[3]["indexes"][0]["name"], "by-kind")
        function = next(c for c in calls if c[0] == "function")
        self.assertEqual(function[2]["EDGE_ORIGIN_FUNCTION"], "mv-deliver")
        self.assertIn(("consumer", "mv-edge", "arn:stream"), calls)
        self.assertEqual(calls[-1], ("stage", self.component.REVISION, "prod"))


class Role(unittest.TestCase):
    def setUp(self):
        self.granted = statics.grants("mv-edge-role")

    def test_the_role_covers_every_call(self):
        calls = statics.dynamodb_calls(REPO / "common" / "edge_cache.py")
        wanted = {statics.action(c) for c in calls}
        wanted.discard("dynamodb:TransactWriteItems")
        wanted |= {"dynamodb:ConditionCheckItem", "dynamodb:PutItem"}   # what a transaction's items need
        self.assertTrue(wanted <= self.granted["table/edge_cache"], wanted - self.granted["table/edge_cache"])
        self.assertIn("dynamodb:Query", self.granted["table/edge_cache/index/by-kind"])

    def test_the_edge_may_ask_the_delivery_function_and_nothing_else(self):
        self.assertEqual(self.granted["function:mv-deliver"], {"lambda:InvokeFunction"})
        self.assertEqual(set(self.granted), {"table/edge_cache", "table/edge_cache/index/by-kind",
                                             "table/assets/stream/*", "function:mv-deliver"})

    def test_no_storage_and_no_keys(self):
        everything = set().union(*self.granted.values())
        self.assertFalse([a for a in everything if a.startswith(("s3:", "kms:"))])

    def test_the_function_uses_only_its_store_and_lambda(self):
        for path in list(SERVICE.glob("*.py")) + [REPO / "common" / "edge_cache.py"]:
            for client in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", path.read_text()):
                self.assertIn(client[0] or client[1], ("dynamodb", "lambda"), path.name)


class Sources(unittest.TestCase):
    def test_the_function_names_no_kind(self):
        found = [hit for path in SERVICE.glob("*.py") for hit in statics.kind_names_in(path)]
        found += statics.kind_names_in(REPO / "common" / "edge_cache.py")
        self.assertEqual(found, [])

    def test_the_edge_reads_no_catalog_record(self):
        for path in SERVICE.glob("*.py"):
            source = path.read_text()
            self.assertNotIn("assets.get", source, path.name)
            self.assertNotIn("profiles", source, path.name)

    def test_the_runbook_lists_every_action_and_the_policy(self):
        maintenance = indexer_env.load("edge", "maintenance")
        policy = sys.modules["policy"]
        try:
            text = (REPO / "docs" / "runbooks" / "edge-cache.md").read_text()
            for action in maintenance.ACTIONS:
                self.assertIn(f'"action": "{action}"', text, action)
            for number in (policy.TTL_SEC, policy.NEGATIVE_TTL_SEC, policy.LINK_MARGIN_SEC):
                self.assertIn(str(number), text)
            self.assertIn("origin_unavailable", text)
        finally:
            indexer_env.unload("edge")

    def test_the_adr_names_the_table_and_the_fence(self):
        text = (REPO / "docs" / "adr" / "0017-edge-cache.md").read_text()
        self.assertIn("edge_cache", text)
        self.assertIn("fence", text)


if __name__ == "__main__":
    unittest.main()
