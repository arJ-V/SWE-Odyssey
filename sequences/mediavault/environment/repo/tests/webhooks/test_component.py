"""The webhooks component, role, runbook and ADR agree with the function.

- The tenant's routes go to the PortalAPI through its contribution hook, and the function answers
  exactly those; the component deploys before the portal.
- The queue's attempts are the function's; the function follows the `assets` stream the way the other
  consumers do (deploy/components/_assets_stream.py).
- The role covers every call and nothing more.
- No kind is named in the function; the runbook lists every route, error code and action.
"""

from __future__ import annotations

import re
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "webhooks"
STORE = REPO / "common" / "webhook_store.py"


def calls(service: str, *paths) -> set[str]:
    found = set()
    for path in paths:
        found |= set(re.findall(rf"aws\.client\(\"{service}\"\)\.([a-z_]+)\(", path.read_text()))
        found |= set(re.findall(r"\bsqs\.([a-z_]+)\(", path.read_text())) if service == "sqs" else set()
    return found


def camel(call: str) -> str:
    return "".join(part.title() for part in call.split("_"))


class Component(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("webhooks")
        indexer_env.load("webhooks")
        import queueing
        import routes
        self.routes, self.queueing = routes, queueing

    def tearDown(self):
        indexer_env.unload("webhooks")

    def test_routes_are_the_functions(self):
        self.assertEqual({(r["method"], r["path"]) for r in self.component.PORTAL_ROUTES}, set(self.routes.ROUTES))
        self.assertEqual({r["function"] for r in self.component.PORTAL_ROUTES}, {"mv-webhooks"})

    def test_the_portal_takes_the_routes(self):
        portal = statics.load_component("portal_api")
        found = portal.contributions()
        routes, revision = found["webhooks"]
        self.assertEqual(routes, self.component.PORTAL_ROUTES)
        self.assertIn(f"webhooks.{revision}", portal.published_revision(found))
        self.assertLess(self.component.ORDER, portal.ORDER)

    def test_attempts_and_names_agree_with_the_function(self):
        self.assertEqual(self.component.MAX_ATTEMPTS, self.queueing.MAX_ATTEMPTS)
        self.assertEqual(len(self.queueing.BACKOFF_SEC), self.component.MAX_ATTEMPTS - 1)
        self.assertEqual((self.component.QUEUE, self.component.DEAD_LETTERS),
                         (self.queueing.QUEUE, self.queueing.DEAD_LETTERS))
        self.assertGreaterEqual(self.component.VISIBILITY_SEC, 6 * self.component.TIMEOUT_SEC)
        policy = self.component.queue_attributes("arn:dlq")
        self.assertIn('"maxReceiveCount": 8', policy["RedrivePolicy"])

    def test_it_follows_the_assets_stream_like_the_other_consumers(self):
        source = (REPO / "deploy" / "components" / "webhooks.py").read_text()
        self.assertIn("stream.ensure_consumer(FUNCTION, stream_arn)", source)
        self.assertIn('ttl="expires_at"', source)


class Role(unittest.TestCase):
    def setUp(self):
        self.granted = statics.grants("mv-webhooks-role")

    def test_the_table_grants_are_the_stores_calls(self):
        store_calls = {statics.action(c) for c in statics.dynamodb_calls(STORE)}
        self.assertEqual(self.granted["table/webhooks"], store_calls)
        catalog_calls = {statics.action(c) for c in statics.dynamodb_calls(SERVICE / "catalog.py")}
        self.assertEqual(self.granted["table/assets"], catalog_calls)
        self.assertEqual(self.granted["table/tenants"], {"dynamodb:GetItem"})       # tenants.get, for the routes

    def test_the_queue_grants_are_the_functions_calls(self):
        # SendMessageBatch is authorised as SendMessage
        used = {"sqs:" + camel(c).replace("SendMessageBatch", "SendMessage")
                for c in calls("sqs", *SERVICE.glob("*.py"))} | {"sqs:GetQueueUrl"}
        # the event source mapping receives and deletes on the function's behalf
        used |= {"sqs:ReceiveMessage", "sqs:DeleteMessage"}
        self.assertEqual(self.granted["webhook-deliveries"] | self.granted.get(
            "webhook-dlq", set()), used)
        self.assertNotIn("sqs:SendMessage", self.granted["webhook-dlq"])

    def test_kms_is_the_content_key_for_secrets_only(self):
        used = {"kms:" + camel(c) for c in calls("kms", STORE)}
        self.assertEqual(used, {"kms:Encrypt", "kms:Decrypt"})
        self.assertEqual(self.granted["key/*"], used)
        text = (REPO / "iam" / "mv-webhooks-role.json").read_text()
        self.assertIn('"kms:ResourceAliases": "alias/mv-content"', text)
        self.assertNotIn("s3:", text)

    def test_the_function_reaches_dynamodb_sqs_and_kms_only(self):
        for path in list(SERVICE.glob("*.py")) + [STORE]:
            for found in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", path.read_text()):
                self.assertIn(found[0] or found[1], ("dynamodb", "sqs", "kms", "queue_url"), path.name)


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        for path in sorted(SERVICE.glob("*.py")) + [STORE]:
            self.assertEqual(statics.kind_names_in(path), [], path.name)

    def test_the_runbook_lists_every_route_error_and_action(self):
        text = (REPO / "docs" / "runbooks" / "webhooks.md").read_text()
        component = statics.load_component("webhooks")
        for route in component.PORTAL_ROUTES:
            self.assertIn(f"`{route['method']} {route['path']}`", text)
        codes = set()
        for path in SERVICE.glob("*.py"):
            codes |= set(re.findall(r"ApiError\(\d+, \"([a-z_]+)\"", path.read_text()))
        for code in sorted(codes):
            self.assertIn(f"`{code}`", text, code)
        indexer_env.load("webhooks", "actions")
        import actions
        try:
            for name in actions.ACTIONS:
                self.assertIn(f'"action": "{name}"', text, name)
        finally:
            indexer_env.unload("webhooks")

    def test_the_event_types_are_documented(self):
        indexer_env.load("webhooks", "events")
        import events
        try:
            adr = (REPO / "docs" / "adr" / "0019-webhooks.md").read_text()
            for kind in events.TYPES:
                self.assertIn(f"`{kind}`", adr)
        finally:
            indexer_env.unload("webhooks")


if __name__ == "__main__":
    unittest.main()
