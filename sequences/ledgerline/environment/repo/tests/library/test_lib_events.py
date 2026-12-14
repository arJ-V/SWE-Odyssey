"""common/events.py (ADR-0004): the catalog's files, stamping and validating, what publish() sends and
which versions parse() accepts. The mechanics are tested on a small catalog of their own, so the tests
do not change when the real catalog gains a version."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from common import aws, events, registry, settings  # noqa: E402

SCHEMAS = {
    1: {"type": "object", "required": ["version", "txn_ref"], "additionalProperties": False,
        "properties": {"version": {"type": "integer"}, "txn_ref": {"type": "string"}}},
    2: {"type": "object", "required": ["version", "txn_ref", "currency"], "additionalProperties": False,
        "properties": {"version": {"type": "integer"}, "txn_ref": {"type": "string"}, "currency": {"type": "string"}}},
    3: {"type": "object", "required": ["version", "txn_ref", "currency", "fee"], "additionalProperties": False,
        "properties": {"version": {"type": "integer"}, "txn_ref": {"type": "string"}, "currency": {"type": "string"},
                       "fee": {"type": "integer"}}},
}


class FakeEvents:
    def __init__(self, failed=False):
        self.sent, self.failed = [], failed

    def put_events(self, Entries):
        self.sent += Entries
        if self.failed:
            return {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "InternalFailure", "ErrorMessage": "try later"}]}
        return {"FailedEntryCount": 0, "Entries": [{"EventId": "e1"}]}


class CatalogFilesTest(unittest.TestCase):
    def test_every_version_up_to_current_has_its_schema(self):
        for detail_type, entry in events.catalog().items():
            current = int(entry["current"])
            self.assertEqual(sorted(int(v) for v in entry["versions"]), list(range(1, current + 1)), detail_type)
            for version in range(1, current + 1):
                with self.subTest(event=f"{detail_type} v{version}"):
                    schema = events.schema_for(detail_type, version)
                    self.assertEqual(schema.get("type"), "object")
                    self.assertIn("version", schema.get("required", []))

    def test_unknown_detail_types_are_refused(self):
        with self.assertRaises(events.EventRejected):
            events.current_version("NoSuchEvent")


class Mechanics(unittest.TestCase):
    current = 2

    def setUp(self):
        catalog = {"TestPosted": {"current": self.current, "versions": {v: {"sha256": "-"} for v in range(1, self.current + 1)}}}
        patches = [mock.patch.object(events, "catalog", return_value=catalog),
                   mock.patch.object(events, "schema_for", side_effect=lambda t, v: SCHEMAS[v])]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        saved = dict(aws._clients)
        self.addCleanup(lambda: (aws._clients.clear(), aws._clients.update(saved)))


class BuildAndPublishTest(Mechanics):
    def test_build_stamps_the_current_version(self):
        self.assertEqual(events.build("TestPosted", {"txn_ref": "cap_1", "currency": "USD"}),
                         {"version": 2, "txn_ref": "cap_1", "currency": "USD"})

    def test_a_detail_that_does_not_conform_is_never_sent(self):
        aws._clients["events"] = sent = FakeEvents()
        for detail in ({"txn_ref": "cap_1"}, {"txn_ref": "cap_1", "currency": "USD", "payer": "x"}):
            with self.subTest(detail=detail), self.assertRaises(events.EventRejected):
                events.publish("TestPosted", detail)
        self.assertEqual(sent.sent, [])

    def test_publish_sends_one_entry_to_the_bus(self):
        aws._clients["events"] = sent = FakeEvents()
        body = events.publish("TestPosted", {"txn_ref": "cap_1", "currency": "USD"})
        [entry] = sent.sent
        self.assertEqual((entry["EventBusName"], entry["Source"], entry["DetailType"]),
                         (settings.EVENT_BUS, settings.EVENT_SOURCE, "TestPosted"))
        self.assertEqual(json.loads(entry["Detail"]), body)

    def test_a_refused_entry_raises_although_the_call_succeeded(self):
        aws._clients["events"] = FakeEvents(failed=True)
        with self.assertRaises(events.PublishFailed) as raised:
            events.publish("TestPosted", {"txn_ref": "cap_1", "currency": "USD"})
        self.assertIn("InternalFailure", str(raised.exception))


class ParseTest(Mechanics):
    current = 3

    def test_current_and_previous_versions_are_read(self):
        events.parse("TestPosted", {"version": 3, "txn_ref": "cap_1", "currency": "JPY", "fee": 0})
        events.parse("TestPosted", {"version": 2, "txn_ref": "cap_1", "currency": "USD"})

    def test_older_versions_and_nonsense_are_refused(self):
        for detail in ({"version": 1, "txn_ref": "cap_1"}, {"version": 4, "txn_ref": "cap_1"},
                       {"version": "3", "txn_ref": "cap_1"}, {"version": True, "txn_ref": "cap_1"},
                       {"txn_ref": "cap_1"}, {"version": 3, "txn_ref": "cap_1"}):
            with self.subTest(detail=detail), self.assertRaises(events.EventRejected):
                events.parse("TestPosted", detail)


class RegistryCacheTest(unittest.TestCase):
    def test_a_registry_is_read_once(self):
        registry.load_yaml.cache_clear()
        self.addCleanup(registry.load_yaml.cache_clear)
        with mock.patch.object(registry.yamlish, "loads", wraps=registry.yamlish.loads) as loads:
            first = registry.load_yaml("posting_rules.yaml")
            again = registry.load_yaml("posting_rules.yaml")
        self.assertIs(first, again)
        self.assertEqual(loads.call_count, 1)
        self.assertIn("roles", first)


if __name__ == "__main__":
    unittest.main()
