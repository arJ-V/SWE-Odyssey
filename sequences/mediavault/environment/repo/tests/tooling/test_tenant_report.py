"""tools/tenant_report.py: one tenant's account, library counts and features, each section from its own
function; a section that cannot answer does not stop the report; nothing of the contract or watermark."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from tests.indexer import fakes, indexer_env
from tests.tooling import tools_env

TENANT = "t-devreport"


class Report(unittest.TestCase):
    def setUp(self):
        self.fake = indexer_env.install()
        self.fake.dynamo.put_plain("tenants", {
            "tenant_id": TENANT, "name": "Dev Report", "plan": "studio", "quota_bytes": 1000, "used_bytes": 250,
            "usage_reported_at": 1780272000, "kms_alias": "alias/mv-tenant-devreport",
            "contract": {"signed": "2026-01-01", "clauses": {"dev_clause": "a clause of the dev tenant"}},
            "watermark": {"bucket": "mv-branding", "key": "dev/mark.png"}})
        for state, media in (("ready", "video"), ("ready", "audio"), ("failed", "image"), ("uploaded", None)):
            record = indexer_env.asset(TENANT, media=media or "image", state=state, kinds=())
            if media is None:
                record.pop("media_type")
            self.fake.dynamo.put_plain("assets", record)
        self.fake.dynamo.put_plain("assets", indexer_env.asset("t-develse", state="ready", kinds=()))
        self.fake.lam.functions.update({
            "mv-indexer": lambda e: {"ok": True, "tenant_id": e["tenant_id"], "documents": 3, "terms": 40, "truncated": 0},
            "mv-webhooks": lambda e: {"ok": True, "endpoints": [{"status": "enabled"}, {"status": "disabled", "failing_since": 1}]},
            "mv-export": lambda e: {"ok": True, "exports": [{"export_id": "exp-2", "state": "complete", "assets": 4, "files": 9},
                                                           {"export_id": "exp-1", "state": "failed"}], "more": 0},
        })
        self.tool = tools_env.tool("tenant_report")

    def tearDown(self):
        indexer_env.uninstall()

    def test_every_section(self):
        found = self.tool.report(TENANT)
        self.assertEqual(found["account"], {"tenant_id": TENANT, "name": "Dev Report", "plan": "studio",
                                            "quota_bytes": 1000, "used_bytes": 250, "own_key": True,
                                            "usage_recorded": "2026-06-01T00:00:00Z", "percent_used": 25.0})
        self.assertEqual(found["library"], {"assets": 4, "by_state": {"failed": 1, "ready": 2, "uploaded": 1},
                                            "by_media_type": {"audio": 1, "image": 1, "not inspected": 1, "video": 1}})
        self.assertEqual(found["search"], {"documents": 3})
        self.assertEqual(found["webhooks"], {"endpoints": 2, "by_status": {"enabled": 1, "disabled": 1}, "failing": 1})
        self.assertEqual(found["exports"]["exports"], 2)
        self.assertEqual(found["exports"]["latest"][0], {"export_id": "exp-2", "state": "complete", "assets": 4, "files": 9})

    def test_a_section_that_cannot_answer(self):
        found = self.tool.report(TENANT)
        self.assertIn("unavailable", found["analysis"])         # no mv-analyze in this stand-in
        self.fake.lam.functions["mv-export"] = lambda e: {"ok": False, "error": "unknown_tenant"}
        self.assertEqual(self.tool.report(TENANT)["exports"], {"unavailable": "unknown_tenant"})

    def test_the_library_is_read_by_projection(self):
        self.fake.dynamo.calls.clear()
        self.tool.library(TENANT)
        self.assertEqual(self.fake.dynamo.calls, [("query", "assets")])

    def test_nothing_of_the_contract_or_the_watermark(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.tool.main(["--tenant", TENANT, "--json"]), 0)
        text = out.getvalue()
        json.loads(text)
        for word in ("contract", "clause", "watermark", "mark.png", "alias/"):
            self.assertNotIn(word, text)

    def test_an_unknown_tenant(self):
        with self.assertRaises(SystemExit):
            self.tool.report("t-devnobody")


if __name__ == "__main__":
    unittest.main()
