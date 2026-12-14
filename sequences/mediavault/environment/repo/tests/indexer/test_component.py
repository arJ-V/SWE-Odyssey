"""The indexer's component, role, stream wiring and documents agree with its function.

- The component adds `GET /search` to the PortalAPI on mv-indexer, as the portal's component
  takes routes from others (deploy/components/portal_api.py).
- The role covers every call the function makes and grants nothing on the catalog but reads.
- The stream helper enables the `assets` stream once, refuses to change its view type, and moves a
  consumer off a stream the table no longer has; its batch fits a Lambda invocation.
- The function names no rendition kind; the runbook lists every operator action, and the ADR the
  table and the caps.
"""

from __future__ import annotations

import sys
import types
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "indexer"


class Component(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("indexer")
        self.handler = indexer_env.load("indexer")

    def tearDown(self):
        indexer_env.unload("indexer")

    def test_the_search_route_goes_to_the_portal_on_this_function(self):
        self.assertEqual(self.component.PORTAL_ROUTES, [{"method": "GET", "path": "/search", "function": "mv-indexer"}])
        self.assertEqual({(r["method"], r["path"]) for r in self.component.PORTAL_ROUTES}, set(self.handler.ROUTES))
        self.assertIsInstance(self.component.PORTAL_REVISION, int)

    def test_the_portal_takes_the_route(self):
        portal = statics.load_component("portal_api")
        found = portal.contributions()
        self.assertIn("indexer", found)
        routes, revision = found["indexer"]
        self.assertEqual(routes, self.component.PORTAL_ROUTES)
        self.assertIn(f"indexer.{revision}", portal.published_revision(found))
        self.assertLess(self.component.ORDER, portal.ORDER)

    def test_deploy_creates_the_table_attaches_the_function_and_writes_no_index(self):
        support = sys.modules["support"]
        calls = []
        saved = {n: getattr(support, n) for n in ("ensure_table", "ensure_function_role", "ensure_function")}
        stream = types.SimpleNamespace(ensure=lambda: "arn:stream", ensure_consumer=lambda f, arn: calls.append(("consumer", f, arn)))
        try:
            support.ensure_table = lambda name, key, **kw: calls.append(("table", name, key, kw))
            support.ensure_function_role = lambda role: calls.append(("role", role)) or "arn:role"
            support.ensure_function = lambda name, **kw: calls.append(("function", name, kw["code"][:2]))
            self.component._assets_stream = lambda: stream
            self.component.deploy()
        finally:
            for name, value in saved.items():
                setattr(support, name, value)
        self.assertEqual(calls[0], ("table", "search_index", "tenant_id", {"sort": "entry"}))
        self.assertIn(("role", "mv-indexer-role"), calls)
        self.assertIn(("function", "mv-indexer", b"PK"), calls)
        self.assertEqual(calls[-1], ("consumer", "mv-indexer", "arn:stream"))


class Role(unittest.TestCase):
    def test_the_role_covers_every_call(self):
        granted = statics.grants("mv-indexer-role")
        index_calls = statics.dynamodb_calls(REPO / "common" / "search_index.py")
        self.assertEqual({statics.action(c) for c in index_calls}, granted["table/search_index"],
                         "exactly what the index module calls")
        catalog_calls = statics.dynamodb_calls(SERVICE / "maintenance.py", SERVICE / "catalog.py")
        self.assertIn("batch_get_item", catalog_calls)
        self.assertTrue({statics.action(c) for c in catalog_calls} <= granted["table/assets"])

    def test_the_catalog_is_only_read(self):
        granted = statics.grants("mv-indexer-role")
        self.assertEqual(granted["table/assets"], {"dynamodb:BatchGetItem", "dynamodb:Query"})
        self.assertEqual(granted["table/assets/stream/*"],
                         {"dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator", "dynamodb:ListStreams"})
        self.assertEqual(set(granted), {"table/assets", "table/assets/stream/*", "table/search_index"})

    def test_the_function_reaches_no_other_service(self):
        import re
        for path in list(SERVICE.glob("*.py")) + [REPO / "common" / "search_index.py"]:
            for client in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", path.read_text()):
                self.assertEqual(client[0] or client[1], "dynamodb", path.name)


class FakeDynamoForStream:
    def __init__(self, spec=None):
        self.spec = spec
        self.updates = []

    def describe_table(self, TableName):
        table = {"TableStatus": "ACTIVE", "TableName": TableName}
        if self.spec:
            table["StreamSpecification"] = self.spec
            table["LatestStreamArn"] = "arn:aws:dynamodb:us-east-1:000000000000:table/assets/stream/new"
        return {"Table": table}

    def update_table(self, TableName, StreamSpecification):
        self.updates.append(StreamSpecification)
        self.spec = StreamSpecification


class FakeLambdaForStream:
    def __init__(self, mappings):
        self.mappings = mappings
        self.deleted = []

    def list_event_source_mappings(self, FunctionName):
        return {"EventSourceMappings": self.mappings}

    def delete_event_source_mapping(self, UUID):
        self.deleted.append(UUID)


class AssetsStream(unittest.TestCase):
    def setUp(self):
        statics.load_component("indexer")
        self.stream = statics.load_component("_assets_stream")
        self.support = sys.modules["support"]
        self.saved = {n: getattr(self.support, n) for n in ("client", "ensure_mapping", "log")}
        self.support.log = lambda message: None

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(self.support, name, value)

    def use(self, **clients):
        self.support.client = lambda service: clients[service]

    def test_the_stream_is_enabled_once_with_keys_only(self):
        dynamo = FakeDynamoForStream()
        self.use(dynamodb=dynamo)
        arn = self.stream.ensure(timeout=1)
        self.assertTrue(arn.endswith("/stream/new"))
        self.assertEqual(dynamo.updates, [{"StreamEnabled": True, "StreamViewType": "KEYS_ONLY"}])
        self.stream.ensure(timeout=1)
        self.assertEqual(len(dynamo.updates), 1)

    def test_a_stream_of_another_view_type_is_not_changed(self):
        dynamo = FakeDynamoForStream({"StreamEnabled": True, "StreamViewType": "NEW_AND_OLD_IMAGES"})
        self.use(dynamodb=dynamo)
        with self.assertRaises(self.stream.StreamError):
            self.stream.ensure(timeout=1)
        self.assertEqual(dynamo.updates, [])

    def test_a_consumer_moves_off_an_earlier_stream(self):
        lam = FakeLambdaForStream([
            {"UUID": "old", "EventSourceArn": "arn:aws:dynamodb:us-east-1:000000000000:table/assets/stream/old"},
            {"UUID": "queue", "EventSourceArn": "arn:aws:sqs:us-east-1:000000000000:ingest-queue"}])
        self.use(**{"lambda": lam})
        attached = []
        self.support.ensure_mapping = lambda function, arn, **settings: attached.append((function, arn, settings)) or "uuid"
        self.stream.ensure_consumer("mv-indexer", "arn:aws:dynamodb:us-east-1:000000000000:table/assets/stream/new")
        self.assertEqual(lam.deleted, ["old"])
        function, arn, settings = attached[0]
        self.assertTrue(arn.endswith("/stream/new"))
        self.assertEqual(settings["response_types"], ["ReportBatchItemFailures"])
        self.assertEqual(settings["StartingPosition"], "TRIM_HORIZON")
        self.assertTrue(settings["BisectBatchOnFunctionError"])

    def test_a_batch_fits_one_invocation_whatever_the_records_hold(self):
        self.assertEqual(self.stream.VIEW, "KEYS_ONLY")
        key_record, invocation_limit = 1024, 6 * 1024 * 1024
        self.assertLessEqual(self.stream.BATCH * key_record, invocation_limit)
        self.assertLessEqual(self.stream.BATCH, 1000, "the most a DynamoDB stream mapping takes")


class Sources(unittest.TestCase):
    def test_the_function_names_no_kind(self):
        found = [hit for path in SERVICE.glob("*.py") for hit in statics.kind_names_in(path)]
        self.assertEqual(found, [])

    def test_the_runbook_lists_every_operator_action_and_error(self):
        maintenance = indexer_env.load("indexer", "maintenance")
        try:
            text = (REPO / "docs" / "runbooks" / "search.md").read_text()
            for action in maintenance.ACTIONS:
                self.assertIn(f'"action": "{action}"', text, action)
        finally:
            indexer_env.unload("indexer")
        import re
        raised = set(re.findall(r"ApiError\(\s*\d{3},\s*\"([a-z_]+)\"", (SERVICE / "query.py").read_text()))
        for code in raised | {"tenant_required", "no_route", "internal"}:
            self.assertIn(f"`{code}`", text, code)

    def test_the_adr_names_the_table_and_the_caps(self):
        terms = indexer_env.load("indexer", "terms")
        try:
            text = (REPO / "docs" / "adr" / "0016-search.md").read_text()
            self.assertIn("search_index", text)
            self.assertIn(str(terms.MAX_TERMS), text)
        finally:
            indexer_env.unload("indexer")


if __name__ == "__main__":
    unittest.main()
