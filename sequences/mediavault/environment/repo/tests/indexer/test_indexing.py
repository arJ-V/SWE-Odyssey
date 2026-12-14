"""The indexer keeps the index in line with the catalog: documents from records, kinds from the
registry, hidden assets out, and nothing about a record's size able to stop it."""

from __future__ import annotations

import json
import sys
import unittest

from boto3.dynamodb.types import TypeSerializer

from tests.indexer import fakes, indexer_env

_serialize = TypeSerializer().serialize


class IndexerCase(unittest.TestCase):
    def setUp(self):
        self.fake = indexer_env.install()
        self.profiles = indexer_env.Profiles()
        self.handler = indexer_env.load("indexer")
        self.indexing = sys.modules["indexing"]
        self.documents = sys.modules["documents"]
        from common import search_index
        self.index = search_index

    def tearDown(self):
        indexer_env.unload("indexer")
        self.profiles.close()
        indexer_env.uninstall()

    def store(self, *records):
        indexer_env.put_assets(self.fake, *records)

    def doc(self, record):
        return self.index.document(record["tenant_id"], record["asset_id"])

    def writes(self):
        return len([c for c in self.fake.dynamo.calls if c[1] == "search_index" and c[0] in ("batch_write_item", "update_item")])


class Documents(IndexerCase):
    def test_a_shown_asset_is_indexed_with_its_terms(self):
        record = indexer_env.asset(name="Harbour_Sunrise.mov", metadata={"camera": "Alexa"})
        self.store(record)
        outcome = self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertEqual(outcome["outcome"], "indexed")
        doc = self.doc(record)
        self.assertEqual(doc["name"], "Harbour_Sunrise.mov")
        self.assertEqual(doc["asset_state"], "ready")
        self.assertEqual(doc["record_version"], record["version"])
        self.assertIn("alexa", doc["terms"])
        self.assertEqual(doc["terms"]["harbour"], 8)
        self.assertEqual([i["entry"] for i in self.fake.dynamo.plain("search_index")], [f"doc#{record['asset_id']}"],
                         "one item per asset")

    def test_the_document_copies_no_metadata(self):
        record = indexer_env.asset(metadata={"notes": "x " * 50000 + "needle"})
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        doc = self.doc(record)
        self.assertNotIn("metadata", doc)
        self.assertLess(len(json.dumps(doc)), 16 * 1024)

    def test_kinds_come_from_the_registry_and_the_record(self):
        record = indexer_env.asset()
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        expected = sorted(k for k in self.profiles.kinds() if record.get(self.profiles.field(k)))
        self.assertEqual(self.doc(record)["kinds"], expected)

    def test_a_kind_added_to_the_registry_is_listed_with_no_change_here(self):
        field = self.profiles.add("scrubbing")
        record = indexer_env.asset(**{field: "file/scrub"})
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertIn("scrubbing", self.doc(record)["kinds"])

    def test_a_kind_taken_out_of_service_is_dropped_when_the_record_is_indexed_again(self):
        kind = self.profiles.kinds()[0]
        field = self.profiles.field(kind)
        record = indexer_env.asset(kinds=(kind,))
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertIn(kind, self.doc(record)["kinds"])
        self.profiles.remove(kind)
        record.pop(field, None)
        self.store(dict(record, updated_at=record["updated_at"] + 1))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "updated")
        self.assertNotIn(kind, self.doc(record)["kinds"])


class Outcomes(IndexerCase):
    def test_unchanged_record_writes_nothing(self):
        record = indexer_env.asset()
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        writes = len([c for c in self.fake.dynamo.calls if c[0] in ("put_item", "batch_write_item", "update_item")])
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "unchanged")
        after = len([c for c in self.fake.dynamo.calls if c[0] in ("put_item", "batch_write_item", "update_item")])
        self.assertEqual(writes, after)

    def test_a_state_change_updates_the_document_only(self):
        record = indexer_env.asset(state="rendering", kinds=())
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.store(dict(record, state="ready", version=record["version"] + 1))
        outcome = self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertEqual(outcome["outcome"], "updated")
        self.assertEqual(self.doc(record)["asset_state"], "ready")

    def test_changed_terms_replace_the_old_ones(self):
        record = indexer_env.asset(name="old-name.mov")
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.store(dict(record, original_name="fresh-title.mov"))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "indexed")
        self.assertIn("fresh", self.doc(record)["terms"])
        self.assertNotIn("old", self.doc(record)["terms"])

    def test_a_deleted_asset_leaves_the_index_and_a_restored_one_returns(self):
        record = indexer_env.asset(name="keepsake.mov")
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.store(dict(record, state="deleted", version=record["version"] + 1))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "removed")
        self.assertIsNone(self.doc(record))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "absent")
        self.store(dict(record, state="ready", version=record["version"] + 2))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "indexed")
        self.assertIn("keepsake", self.doc(record)["terms"])

    def test_a_record_that_is_gone_leaves_the_index(self):
        record = indexer_env.asset()
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.fake.dynamo.remove_plain("assets", record["tenant_id"], record["asset_id"])
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "removed")
        self.assertEqual(self.fake.dynamo.plain("search_index"), [])

    def test_every_state_but_the_hidden_ones_is_indexed(self):
        from common import assets
        for state in assets.STATES:
            record = indexer_env.asset(state=state, kinds=())
            self.store(record)
            outcome = self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"]
            self.assertEqual(outcome, "absent" if state in self.documents.HIDDEN else "indexed", state)

    def test_a_record_being_created_has_no_state_yet_and_is_indexed(self):
        record = indexer_env.asset(kinds=())
        record.pop("state")
        self.store(record)
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "indexed")
        self.assertEqual(self.doc(record)["asset_state"], "uploaded")


class LargeRecords(IndexerCase):
    def test_an_asset_with_300_kb_of_metadata_indexes_within_the_caps(self):
        value = " ".join(f"scene{i} take{i % 97} reel{i % 13}" for i in range(14000))
        record = indexer_env.asset(name="Longform-Reel.mov", metadata={"shot_list": value})
        self.assertGreater(len(json.dumps(record)), 300 * 1024)
        self.store(record)
        outcome = self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertEqual(outcome["outcome"], "indexed")
        self.assertTrue(outcome["truncated"])
        doc = self.doc(record)
        self.assertTrue(doc["truncated"])
        self.assertIn("longform", doc["terms"])
        item_bytes = len(json.dumps({k: _serialize(v) for k, v in doc.items()}))
        self.assertLess(item_bytes, 400 * 1024 // 10, "a document stays far under the item limit")

    def test_writes_that_come_back_unprocessed_are_sent_again(self):
        record = indexer_env.asset(metadata={"notes": " ".join(f"w{i}" for i in range(60))})
        self.store(record)
        self.fake.dynamo.unprocess_next = 3
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        self.assertIn("w59", self.doc(record)["terms"])


class Bookkeeping(IndexerCase):
    def test_a_change_search_does_not_show_writes_nothing(self):
        record = indexer_env.asset()
        self.store(record)
        self.indexing.refresh(record["tenant_id"], record["asset_id"])
        before = self.writes()
        self.store(dict(record, rendition_sizes={"x": 5}, rendition_bytes=5, size_bytes=99))
        self.assertEqual(self.indexing.refresh(record["tenant_id"], record["asset_id"])["outcome"], "unchanged")
        self.assertEqual(self.writes(), before)

    def test_a_batch_of_changes_is_written_in_batches(self):
        records = [indexer_env.asset(name=f"many-{n}.mov") for n in range(60)]
        self.store(*records)
        result = self.indexing.refresh_many(indexer_env.TENANT, [r["asset_id"] for r in records])
        self.assertEqual(result["outcomes"], {"indexed": 60})
        self.assertEqual(self.writes(), 3, "60 documents in batches of 25")


class Stream(IndexerCase):
    def test_a_batch_refreshes_each_asset_once_from_its_record(self):
        a, b = indexer_env.asset(name="alpha.mov"), indexer_env.asset(name="beta.mov")
        self.store(a, b)
        event = indexer_env.stream_event(("INSERT", a), ("MODIFY", a), ("MODIFY", b), ("MODIFY", a))
        answer = self.handler.handler(event, None)
        self.assertEqual(answer, {"batchItemFailures": []})
        self.assertIsNotNone(self.doc(a))
        self.assertIsNotNone(self.doc(b))
        reads = [c for c in self.fake.dynamo.calls if c[1] == "assets"]
        self.assertEqual(reads, [("batch_get_item", "assets")], "one read for the batch's records")

    def test_the_record_as_read_decides_not_the_change(self):
        record = indexer_env.asset(name="stale-name.mov")
        self.store(record)
        event = indexer_env.stream_event(("MODIFY", record))
        self.store(dict(record, original_name="current-name.mov"))     # changed again before delivery
        self.handler.handler(event, None)
        self.assertIn("current", self.doc(record)["terms"])
        self.assertNotIn("stale", self.doc(record)["terms"])

    def test_a_removed_record_is_taken_out(self):
        record = indexer_env.asset()
        self.store(record)
        self.handler.handler(indexer_env.stream_event(("INSERT", record)), None)
        self.fake.dynamo.remove_plain("assets", record["tenant_id"], record["asset_id"])
        self.handler.handler(indexer_env.stream_event(("REMOVE", (record["tenant_id"], record["asset_id"]))), None)
        self.assertIsNone(self.doc(record))

    def test_a_failure_reports_the_first_record_of_the_failing_tenant(self):
        a, b, c = indexer_env.asset(), indexer_env.asset(indexer_env.OTHER), indexer_env.asset()
        d = indexer_env.asset("t-devthird")
        self.store(a, b, c, d)
        event = indexer_env.stream_event(("MODIFY", a), ("MODIFY", b), ("MODIFY", c), ("MODIFY", d), ("MODIFY", b))
        original = self.fake.dynamo.batch_get_item

        def failing(RequestItems):
            (table, request), = RequestItems.items()
            if table == "assets" and request["Keys"][0]["tenant_id"]["S"] == indexer_env.OTHER:
                raise fakes.error("ProvisionedThroughputExceededException")
            return original(RequestItems)

        self.fake.dynamo.batch_get_item = failing
        answer = self.handler.handler(event, None)
        sequence_of_b = event["Records"][1]["dynamodb"]["SequenceNumber"]
        self.assertEqual(answer, {"batchItemFailures": [{"itemIdentifier": sequence_of_b}]})
        self.assertIsNotNone(self.doc(a))
        self.assertIsNotNone(self.doc(c), "a tenant's changes are handled together")
        self.assertIsNone(self.doc(d), "tenants after the failing one wait for the retry")

    def test_records_left_unprocessed_by_a_batch_read_are_read_again(self):
        records = [indexer_env.asset(name=f"part-{n}.mov") for n in range(5)]
        self.store(*records)
        self.fake.dynamo.unprocess_next = 2
        self.handler.handler(indexer_env.stream_event(*[("MODIFY", r) for r in records]), None)
        self.assertTrue(all(self.doc(r) for r in records))

    def test_records_of_other_tables_are_ignored(self):
        record = indexer_env.asset()
        self.store(record)
        answer = self.handler.handler(indexer_env.stream_event(("MODIFY", record), table="tenants"), None)
        self.assertEqual(answer, {"batchItemFailures": []})
        self.assertIsNone(self.doc(record))


if __name__ == "__main__":
    unittest.main()
