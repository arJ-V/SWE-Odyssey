"""Tenant exports: what an export holds, where, under which key, and how it fails.

What matters most: deleted assets are left out (also when deleted while the export runs); files are
the record's files by the registry, at their key-grammar paths, with checksums of what delivery
serves; a tenant with its own key gets its export under that key; an unreadable file fails the export
and says which file, never an export that silently lacks it.
"""

from __future__ import annotations

import hashlib
import json
import unittest

from common import keys, profiles
from tests.export import export_env
from tests.export.export_env import TENANT

OTHER = "t-devexpother"


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.stack = export_env.Stack()
        self.stack.tenant(TENANT)
        self.stack.tenant(OTHER)

    def tearDown(self):
        self.stack.close()


class WhatIsExported(ExportTest):
    def test_records_and_files_with_checksums_at_grammar_paths(self):
        video, audio = self.stack.asset(metadata={"title": "Harbour"}), self.stack.asset(media="audio")
        failed = self.stack.asset(state="failed", failure_reason="unsupported_container")
        self.stack.asset(OTHER)
        status = self.stack.run()
        self.assertEqual(status["state"], "complete", status)
        manifest, lines = self.stack.exported(TENANT, status["export_id"])
        self.assertEqual({l["asset"]["asset_id"] for l in lines}, {video["asset_id"], audio["asset_id"], failed["asset_id"]})
        by_id = {l["asset"]["asset_id"]: l for l in lines}
        self.assertEqual(by_id[video["asset_id"]]["asset"]["metadata"], {"title": "Harbour"})
        self.assertNotIn("original_key", json.dumps(lines))
        base = self.stack.layout.root(TENANT, status["export_id"])
        files = [f for l in lines for f in l["files"]]
        self.assertEqual(manifest["files"], len(files))
        for item in files:
            self.assertEqual(keys.parse(item["path"]).tenant_id, TENANT)
            stored = self.stack.s3.objects[("mv-exports", base + item["path"])]
            self.assertEqual(hashlib.sha256(stored["Body"]).hexdigest(), item["sha256"])
        expected = ["original"] + sorted(k for k, p in profiles.load_all().items() if "video" in p["applies_to"])
        self.assertEqual([f["kind"] for f in by_id[video["asset_id"]]["files"]], expected)
        self.assertEqual(manifest["assets"], 3)
        self.assertEqual(self.stack.act("verify", tenant_id=TENANT, export_id=status["export_id"], deep=True)["verified"], True)

    def test_what_is_deleted_is_left_out_also_when_deleted_during_the_export(self):
        kept, deleted = self.stack.asset(), self.stack.asset(state="deleted")
        later = self.stack.asset()
        status = self.stack.run(between=lambda page: self.stack.set_state(later, "deleted"))
        _, lines = self.stack.exported(TENANT, status["export_id"])
        self.assertEqual([l["asset"]["asset_id"] for l in lines], [kept["asset_id"]])
        names = " ".join(k for b, k in self.stack.s3.objects if b == "mv-exports")
        self.assertNotIn(deleted["asset_id"], names)
        self.assertNotIn(later["asset_id"], names)
        self.stack.set_state(later, "ready")                      # restored: the next export has it
        _, lines = self.stack.exported(TENANT, self.stack.run()["export_id"])
        self.assertIn(later["asset_id"], [l["asset"]["asset_id"] for l in lines])

    def test_kinds_follow_the_registry(self):
        field = self.stack.profiles.add("scenes_test", applies_to=("video",), content_type="application/json")
        record = self.stack.asset(**{field: "set"})
        retired = sorted(profiles.load_all())[0]
        self.stack.profiles.remove(retired)
        _, lines = self.stack.exported(TENANT, self.stack.run()["export_id"])
        kinds = [f["kind"] for f in lines[0]["files"]]
        self.assertIn("scenes_test", kinds)
        self.assertNotIn(retired, kinds)
        self.assertEqual(lines[0]["asset"]["asset_id"], record["asset_id"])

    def test_assets_not_yet_deliverable_are_exported_with_files_withheld(self):
        rendering = self.stack.asset(state="rendering")
        status = self.stack.run()
        manifest, (line,) = self.stack.exported(TENANT, status["export_id"])
        self.assertEqual(line["asset"]["asset_id"], rendering["asset_id"])
        self.assertEqual(line["files"], [])
        self.assertEqual({w["withheld"] for w in line["withheld"]}, {"not_ready"})
        self.assertEqual(manifest["withheld"], len(line["withheld"]))

    def test_a_tenants_own_key_covers_everything_of_its_export(self):
        self.stack.tenant(TENANT, kms_alias="alias/mv-tenant-devexport")
        self.stack.asset()
        status = self.stack.run()
        base = self.stack.layout.root(TENANT, status["export_id"])
        written = [p for (b, k), p in self.stack.s3.objects.items() if b == "mv-exports" and k.startswith(base)]
        self.assertTrue(written)
        for params in written:
            self.assertEqual(params.get("SSEKMSKeyId"), "alias/mv-tenant-devexport")

    def test_a_file_named_twice_is_copied_once(self):
        first = self.stack.asset()
        field = profiles.load_all()[sorted(profiles.load_all())[0]]["catalog_field"]
        second = self.stack.asset(**{field: "set"})
        self.stack.store(dict(second, **{field: first[field]}))
        before = len(self.stack.delivered)
        manifest, lines = self.stack.exported(TENANT, self.stack.run()["export_id"])
        paths = [f["path"] for l in lines for f in l["files"]]
        self.assertEqual(manifest["files"], len(set(paths)))
        self.assertEqual(len(self.stack.delivered) - before, len(paths) - 1)


class Failures(ExportTest):
    def test_an_unreadable_file_fails_the_export_naming_it(self):
        good, bad = self.stack.asset(), self.stack.asset()
        self.stack.unreadable.add(bad["original_key"])
        status = self.stack.run()
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["error"], "Unreadable")
        self.assertIn(bad["asset_id"], status["cause"])
        self.assertIn("403", status["cause"])
        self.assertFalse(self.stack.act("link", tenant_id=TENANT, export_id=status["export_id"])["ok"])

    def test_a_key_outside_the_grammar_stops_the_export(self):
        record = self.stack.asset()
        self.stack.store(dict(record, original_key="uploads/" + record["asset_id"]))
        self.stack.s3.put_object(Bucket="mv-ingest", Key="uploads/" + record["asset_id"], Body=b"x")
        status = self.stack.run()
        self.assertEqual((status["state"], status["error"]), ("failed", "BadName"))

    def test_one_export_at_a_time_per_tenant(self):
        self.assertTrue(self.stack.act("start", tenant_id=TENANT)["ok"])
        busy = self.stack.act("start", tenant_id=TENANT)
        self.assertEqual(busy["error"], "export_running")
        self.assertTrue(self.stack.act("start", tenant_id=OTHER)["ok"])

    def test_operator_actions_refuse_bad_names(self):
        self.assertEqual(self.stack.act("start", tenant_id="t-devnobody")["error"], "unknown_tenant")
        self.assertEqual(self.stack.act("status", tenant_id="../x", export_id="e")["error"], "bad_request")
        self.assertEqual(self.stack.act("status", tenant_id=TENANT, export_id="exp-20260101T000000Z-abcdef")["error"],
                         "unknown_export")
        self.assertEqual(self.stack.act("nonsense")["error"], "unknown_action")


class Operator(ExportTest):
    def test_status_list_link_and_verify(self):
        self.stack.asset()
        first = self.stack.run()
        second = self.stack.run()
        listed = self.stack.act("list", tenant_id=TENANT)["exports"]
        self.assertEqual([e["export_id"] for e in listed], sorted([first["export_id"], second["export_id"]], reverse=True))
        self.assertEqual(self.stack.act("list", tenant_id=OTHER)["exports"], [])
        link = self.stack.act("link", tenant_id=TENANT, export_id=first["export_id"])
        self.assertIn("manifest.json", link["url"])
        base = self.stack.layout.root(TENANT, first["export_id"])
        self.assertFalse([k for b, k in self.stack.s3.objects if k.startswith(base + ".work/")])
        victim = next(k for b, k in self.stack.s3.objects if k.startswith(base + "tenants/"))
        self.stack.s3.objects[("mv-exports", victim)]["Body"] += b"!"
        shallow = self.stack.act("verify", tenant_id=TENANT, export_id=first["export_id"])
        deep = self.stack.act("verify", tenant_id=TENANT, export_id=first["export_id"], deep=True)
        self.assertFalse(shallow["verified"])
        self.assertEqual(deep["problems"], [victim[len(base):] + ": missing or changed"])

    def test_an_aborted_execution_reads_as_failed(self):
        started = self.stack.act("start", tenant_id=TENANT)
        self.stack.sfn.executions[started["execution"]]["status"] = "ABORTED"
        self.assertEqual(self.stack.act("status", tenant_id=TENANT, export_id=started["export_id"])["state"], "failed")


if __name__ == "__main__":
    unittest.main()
