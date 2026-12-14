"""tools/audit_export.py reads back what mv-export wrote (the real export, through tests/export's
stand-ins) and finds nothing; each way an export can be wrong is then found and named."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from common import aws
from tests.export import export_env
from tests.tooling import tools_env

TENANT = export_env.TENANT
BUCKET = "mv-exports"


class Store(export_env.Store):
    """The export store, answering HeadObject with the key an object was written under."""

    def head_object(self, Bucket, Key):
        answer = super().head_object(Bucket, Key)
        params = self.objects[(Bucket, Key)]
        if params.get("SSEKMSKeyId"):
            answer["SSEKMSKeyId"] = params["SSEKMSKeyId"]
        return answer


class Kms:
    def describe_key(self, KeyId):
        return {"KeyMetadata": {"KeyId": "k-1", "Arn": "arn:aws:kms:us-east-1:000000000000:key/k-1"}}


class Audit(unittest.TestCase):
    def setUp(self):
        self.stack = export_env.Stack()
        self.stack.s3 = Store()
        aws._clients["s3"] = self.stack.s3
        aws._clients["kms"] = Kms()
        self.stack.tenant(TENANT)
        self.video = self.stack.asset(media="video")
        self.audio = self.stack.asset(media="audio")
        self.stack.asset(media="image", state="failed")
        status = self.stack.run()
        self.assertEqual(status["state"], "complete", status)
        self.export_id = status["export_id"]
        self.root = f"exports/{TENANT}/{self.export_id}/"
        self.tool = tools_env.tool("audit_export")

    def tearDown(self):
        self.stack.close()
        aws._clients.pop("kms", None)

    def audit(self, deep: bool = False):
        audit = self.tool.Audit(TENANT, self.export_id, deep=deep, s3=self.stack.s3)
        return audit.run(), audit.findings

    def edit_part(self, change) -> None:
        """Change the first part's lines, and the manifest's checksum of it, as a broken exporter would."""
        manifest_key = (BUCKET, self.root + "manifest.json")
        manifest = json.loads(self.stack.s3.objects[manifest_key]["Body"])
        part = manifest["parts"][0]
        key = (BUCKET, self.root + part["path"])
        lines = [json.loads(line) for line in self.stack.s3.objects[key]["Body"].decode().splitlines() if line]
        change(lines, manifest)
        data = "".join(json.dumps(line) + "\n" for line in lines).encode()
        self.stack.s3.objects[key]["Body"] = data
        import hashlib
        part.update(size=len(data), sha256=hashlib.sha256(data).hexdigest(), assets=len(lines))
        self.stack.s3.objects[manifest_key]["Body"] = json.dumps(manifest).encode()

    def test_what_the_exporter_writes_is_clean(self):
        for deep in (False, True):
            summary, findings = self.audit(deep)
            self.assertEqual(findings, [], deep)
            self.assertEqual((summary["assets"], summary["findings"]), (3, 0))
        self.assertGreater(summary["files"], 3)

    def test_a_changed_file_is_found(self):
        path = next(k for b, k in self.stack.s3.objects if b == BUCKET and "/original/" in k)
        self.stack.s3.objects[(BUCKET, path)]["Body"] += b"!"
        findings = self.audit()[1]
        self.assertTrue(any("missing, or not" in f for f in findings), findings)
        self.assertTrue(any("missing, or not the file listed" in f for f in self.audit(deep=True)[1]))

    def test_a_stray_object_is_found(self):
        self.stack.s3.put_object(Bucket=BUCKET, Key=self.root + "notes.txt", Body=b"x")
        self.assertEqual(self.audit()[1], [f"strays: notes.txt is in the export but listed nowhere"])

    def test_a_deleted_asset_in_an_export_is_found(self):
        self.edit_part(lambda lines, m: lines[0]["asset"].update(state="deleted"))
        self.assertTrue(any("the portal does not show it" in f for f in self.audit()[1]))

    def test_a_path_outside_the_grammar_or_of_another_asset_is_found(self):
        def move(lines, manifest):
            other = lines[1]["files"][0]["path"]
            lines[1]["files"][0]["path"] = lines[0]["files"][0]["path"]
            lines[0]["files"][0]["path"] = "elsewhere/" + other
        self.edit_part(move)
        findings = self.audit()[1]
        self.assertTrue(any("is not a path of the key grammar" in f for f in findings), findings)
        self.assertTrue(any("is listed as" in f for f in findings), findings)

    def test_a_kind_out_of_service_and_a_wrong_content_type_are_found(self):
        def change(lines, manifest):
            renditions = [f for line in lines for f in line["files"] if f["kind"] != "original"]
            renditions[0]["content_type"] = "application/x-unknown"
        self.edit_part(change)
        self.assertTrue(any("its profile says" in f for f in self.audit()[1]))
        field = self.stack.profiles.kinds()[0]
        self.stack.profiles.remove(field)
        self.assertTrue(any("is not a kind in service" in f for f in self.audit()[1]))

    def test_totals_that_do_not_add_up_are_found(self):
        listed = []
        self.edit_part(lambda lines, manifest: listed.append(manifest["files"]) or manifest.update(files=listed[0] + 1))
        self.assertEqual(self.audit()[1], [f"totals: the parts give {listed[0]} files, the manifest {listed[0] + 1}"])

    def test_a_changed_part_is_found(self):
        manifest = json.loads(self.stack.s3.objects[(BUCKET, self.root + "manifest.json")]["Body"])
        self.stack.s3.objects[(BUCKET, self.root + manifest["parts"][0]["path"])]["Body"] += b"\n"
        self.assertTrue(any("differs from the manifest" in f for f in self.audit()[1]))

    def test_the_tenants_own_key(self):
        self.stack.tenant(TENANT, kms_alias="alias/mv-tenant-devexport")
        findings = self.audit()[1]
        self.assertTrue(findings and all(f.startswith("key:") for f in findings))
        arn = "arn:aws:kms:us-east-1:000000000000:"
        for named, clean in ((arn + "alias/mv-tenant-devexport", True), (arn + "key/alias/mv-tenant-devexport", True),
                             (arn + "key/k-1", True), ("alias/mv-tenant-devexport", True),
                             (arn + "alias/mv-content", False), (arn + "key/k-2", False)):
            for (bucket, key), params in self.stack.s3.objects.items():
                if bucket == BUCKET:
                    params["SSEKMSKeyId"] = named
            self.assertEqual(self.audit()[1] == [], clean, named)

    def test_an_incomplete_export_cannot_be_audited(self):
        del self.stack.s3.objects[(BUCKET, self.root + "manifest.json")]
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = self.tool.main(["--tenant", TENANT, "--export", self.export_id])
        self.assertEqual(code, 2)
        self.assertIn("has no manifest", out.getvalue())

    def test_the_command_prints_findings_and_their_count(self):
        self.stack.s3.put_object(Bucket=BUCKET, Key=self.root + "a.txt", Body=b"x")
        self.stack.s3.put_object(Bucket=BUCKET, Key=self.root + "b.txt", Body=b"x")
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.tool.main(["--tenant", TENANT, "--export", self.export_id, "--limit", "1"])
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "strays: a.txt is in the export but listed nowhere")
        self.assertEqual(lines[1], "... and 1 more")
        self.assertTrue(lines[2].endswith("2 finding(s)"))


if __name__ == "__main__":
    unittest.main()
