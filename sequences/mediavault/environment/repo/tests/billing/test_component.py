"""The billing component, role and runbook agree with the function; the function names no kind and
reads no contract."""

from __future__ import annotations

import re
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "billing"
WRITER = REPO / "common" / "usage_report.py"


class Role(unittest.TestCase):
    def setUp(self):
        self.granted = statics.grants("mv-billing-role")

    def test_the_role_covers_every_call_and_no_more(self):
        catalog_calls = {statics.action(c) for c in statics.dynamodb_calls(SERVICE / "catalog.py")}
        writes = {statics.action(c) for c in statics.dynamodb_calls(WRITER)}
        self.assertEqual(self.granted["table/assets"], {"dynamodb:Query"})
        self.assertEqual(self.granted["table/tenants"], (catalog_calls - {"dynamodb:Query"}) | writes)
        s3_calls = set()
        for path in SERVICE.glob("*.py"):
            s3_calls |= {"s3:" + "".join(p.title() for p in c.split("_"))
                         for c in re.findall(r"aws\.s3\(\)\.([a-z_0-9]+)\(", path.read_text())}
        s3_calls = {"s3:ListBucket" if c == "s3:ListObjectsV2" else c for c in s3_calls}
        self.assertEqual(self.granted["mv-reports/*"] | self.granted["mv-reports"], s3_calls)
        self.assertEqual(self.granted["key/*"], {"kms:Decrypt", "kms:GenerateDataKey"})
        self.assertEqual(set(self.granted), {"table/assets", "table/tenants", "mv-reports/*", "mv-reports", "key/*"})

    def test_the_reports_bucket_is_under_the_key_the_role_holds(self):
        component = statics.load_component("billing")
        text = (REPO / "iam" / "mv-billing-role.json").read_text()
        self.assertIn(f'"kms:ResourceAliases": "{component.CONTENT_KEY}"', text)
        indexer_env.load("billing", "reports")
        import reports
        try:
            self.assertEqual(reports.BUCKET, component.BUCKET)
        finally:
            indexer_env.unload("billing")


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        for path in sorted(SERVICE.glob("*.py")):
            self.assertEqual(statics.kind_names_in(path), [], path.name)

    def test_billing_reads_no_contract_and_no_storage(self):
        for path in sorted(SERVICE.glob("*.py")) + [WRITER]:
            code = "".join(literal for _, literal in statics.strings(path))
            for word in ("contract", "clauses", "StorageClass", "head_object", "mv-ingest", "mv-renditions"):
                self.assertNotIn(word, code, path.name)

    def test_one_writer_of_used_bytes(self):
        for path in sorted(SERVICE.glob("*.py")):
            self.assertEqual(statics.dynamodb_calls(path) & {"put_item", "update_item", "transact_write_items"}, set(),
                             path.name)

    def test_the_runbook_lists_every_action(self):
        text = (REPO / "docs" / "runbooks" / "billing.md").read_text()
        indexer_env.load("billing")
        import handler
        try:
            for name in handler.ACTIONS:
                self.assertIn(f'"action": "{name}"', text, name)
        finally:
            indexer_env.unload("billing")
        import_bill = (SERVICE / "bill.py").read_text()
        for column in re.findall(r'"([a-z_]+)"', import_bill.split("DAILY_COLUMNS = (")[1].split(")")[0]):
            self.assertIn(column, text, column)


if __name__ == "__main__":
    unittest.main()
