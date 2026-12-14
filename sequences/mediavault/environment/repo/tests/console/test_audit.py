"""common/audit.py: a console change and its audit entry are written together or not at all."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from common import audit  # noqa: E402
from tests.console import console_env  # noqa: E402


class UpdateExpression(unittest.TestCase):
    def test_conditions_on_what_was_read(self):
        args = audit.update_expression([audit.Change(("quota_bytes",), 10, 20)])
        self.assertEqual(args["UpdateExpression"], "SET #p0 = :a0")
        self.assertIn("#p0 = :b0", args["ConditionExpression"])
        self.assertIn("attribute_exists(#tenant_id)", args["ConditionExpression"])
        self.assertEqual(args["ExpressionAttributeNames"]["#p0"], "quota_bytes")

    def test_absent_before_and_after(self):
        args = audit.update_expression([audit.Change(("contract", "clauses", "x"), audit.ABSENT, "text"),
                                        audit.Change(("watermark",), {"bucket": "b", "key": "k"}, audit.ABSENT)])
        self.assertIn("attribute_not_exists(#p0.#p1.#p2)", args["ConditionExpression"])
        self.assertTrue(args["UpdateExpression"].startswith("SET #p0.#p1.#p2 = :a0"))
        self.assertTrue(args["UpdateExpression"].endswith("REMOVE #p3"))

    def test_overlapping_changes_are_refused(self):
        with self.assertRaises(ValueError):
            audit.update_expression([audit.Change(("contract",), audit.ABSENT, {}),
                                     audit.Change(("contract", "signed"), audit.ABSENT, "2026-01-01")])

    def test_usage_is_never_a_console_change(self):
        for path in (("used_bytes",), ("tenant_id",)):
            with self.assertRaises(ValueError):
                audit.Change(path, 1, 2)

    def test_nothing_to_change(self):
        with self.assertRaises(ValueError):
            audit.update_expression([])


class Trail(unittest.TestCase):
    def setUp(self):
        self.dynamo, self.s3, self.kms = console_env.install()
        console_env.tenant(self.dynamo, "t-acme", quota_bytes=100, used_bytes=40)

    def tearDown(self):
        console_env.uninstall()

    def record(self):
        return next(t for t in self.dynamo.items("tenants") if t["tenant_id"] == "t-acme")

    def test_change_and_entry_together(self):
        entry = audit.change_tenant("t-acme", [audit.Change(("quota_bytes",), 100, 200)], operator="ana",
                                    action="tenant.quota", reason="bought more")
        self.assertEqual(self.record()["quota_bytes"], 200)
        stored = self.dynamo.items("audit")
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["subject"], "tenant:t-acme")
        self.assertEqual(stored[0]["entry"], entry.entry)
        [change] = audit.history("tenant:t-acme")[0].changes
        self.assertEqual(audit.recorded_value(change["before"]), 100)
        self.assertEqual(audit.recorded_value(change["after"]), 200)

    def test_stale_change_writes_nothing(self):
        with self.assertRaises(audit.Stale):
            audit.change_tenant("t-acme", [audit.Change(("quota_bytes",), 99, 200)], operator="ana",
                                action="tenant.quota", reason="bought more")
        self.assertEqual(self.record()["quota_bytes"], 100)
        self.assertEqual(self.dynamo.items("audit"), [])

    def test_missing_tenant(self):
        with self.assertRaises(audit.Missing):
            audit.change_tenant("t-nobody", [audit.Change(("name",), audit.ABSENT, "x")], operator="ana",
                                action="tenant.rename", reason="typo fix")
        self.assertEqual(self.dynamo.items("audit"), [])

    def test_create_once(self):
        record = {"tenant_id": "t-new", "name": "New", "plan": "team", "quota_bytes": 5, "used_bytes": 0}
        audit.create_tenant(record, operator="ana", reason="signed up")
        with self.assertRaises(audit.Exists):
            audit.create_tenant(dict(record, name="Other"), operator="bo", reason="signed up again")
        self.assertEqual([t["name"] for t in self.dynamo.items("tenants") if t["tenant_id"] == "t-new"], ["New"])
        [entry] = audit.history("tenant:t-new")
        self.assertNotIn(["used_bytes"], [c["path"] for c in entry.changes])

    def test_absent_is_not_null(self):
        audit.change_tenant("t-acme", [audit.Change(("kms_alias",), audit.ABSENT, "alias/mv-tenant-acme")],
                            operator="ana", action="key.register", reason="contract signed")
        [change] = audit.history("tenant:t-acme")[0].changes
        self.assertIs(audit.recorded_value(change["before"]), audit.ABSENT)

    def test_history_newest_first_and_by_operator(self):
        for i, who in enumerate(("ana", "bo", "ana")):
            audit.change_tenant("t-acme", [audit.Change(("quota_bytes",), 100 + i, 101 + i)], operator=who,
                                action="tenant.quota", reason=f"step {i}")
        reasons = [e.reason for e in audit.history("tenant:t-acme")]
        self.assertEqual(reasons, ["step 2", "step 1", "step 0"])
        self.assertEqual([e.reason for e in audit.by_operator("ana")], ["step 2", "step 0"])
        self.assertEqual(len(audit.history("tenant:t-acme", limit=2)), 2)

    def test_concurrent_usage_change_survives(self):
        """Usage moves while a quota change is in flight; the quota change leaves it where it went."""
        def ledger_moves(_items):
            self.dynamo.put_plain("tenants", dict(self.record(), used_bytes=75))
        self.dynamo.before_transaction = ledger_moves
        audit.change_tenant("t-acme", [audit.Change(("quota_bytes",), 100, 300)], operator="ana",
                            action="tenant.quota", reason="bought more")
        self.assertEqual((self.record()["quota_bytes"], self.record()["used_bytes"]), (300, 75))


if __name__ == "__main__":
    unittest.main()
