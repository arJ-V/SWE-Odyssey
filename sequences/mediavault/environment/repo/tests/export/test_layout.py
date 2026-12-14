"""Names in the export bucket, and exports that take more than one page."""

from __future__ import annotations

import json
import sys
import unittest
from unittest import mock

from common import keys
from tests.export import export_env
from tests.export.export_env import TENANT
from tests.indexer import indexer_env


class Names(unittest.TestCase):
    def setUp(self):
        indexer_env.load("export", "layout")
        self.layout = sys.modules["layout"]

    def tearDown(self):
        indexer_env.unload("export")

    def test_roots_and_names(self):
        export_id = self.layout.new_export_id(1780272000)
        self.assertRegex(export_id, r"^exp-20260601T000000Z-[0-9a-f]{6}$")
        base = self.layout.root(TENANT, export_id)
        self.assertEqual(base, f"exports/{TENANT}/{export_id}/")
        self.assertTrue(base.startswith(self.layout.tenant_root(TENANT)))
        self.assertEqual(self.layout.export_of(base), export_id)
        self.assertEqual([self.layout.part(n) for n in (0, 9, 10)],
                         sorted(self.layout.part(n) for n in (10, 0, 9)))
        self.assertTrue(self.layout.page(base, 3).startswith(self.layout.work(base)))

    def test_bad_names_are_refused(self):
        for tenant_id, export_id in (("../t-x", None), ("t-x/y", None), ("T-UPPER", None), (TENANT, "exp-1"),
                                     (TENANT, "exp-20260601T000000Z-abcdef/.."), (None, None)):
            with self.assertRaises(self.layout.BadName, msg=(tenant_id, export_id)):
                self.layout.root(tenant_id, export_id) if export_id else self.layout.tenant_root(tenant_id)

    def test_file_paths_are_the_records_keys_in_the_grammar(self):
        original = keys.rendition_key(TENANT, "ast-1", keys.ORIGINAL, "source")
        rendition = keys.rendition_key(TENANT, "ast-1", "some_kind", "out.bin")
        self.assertEqual(self.layout.file_path(original, TENANT), original)
        self.assertEqual(self.layout.file_path(rendition, TENANT), rendition)
        for bad in ("orig/ast-1", keys.rendition_key("t-develse", "ast-1", keys.ORIGINAL, "source"), ""):
            with self.assertRaises(self.layout.BadName):
                self.layout.file_path(bad, TENANT)


class Pages(unittest.TestCase):
    def setUp(self):
        self.stack = export_env.Stack()
        self.stack.tenant(TENANT)

    def tearDown(self):
        self.stack.close()

    def test_many_pages_make_one_manifest(self):
        made = [self.stack.asset(media=media) for media in ("video", "audio", "image") * 3]
        with mock.patch.object(self.stack.tasks, "PAGE_SIZE", 4):
            status = self.stack.run()
        self.assertEqual((status["state"], status["pages"], status["planned"]), ("complete", 3, 9))
        manifest, lines = self.stack.exported(TENANT, status["export_id"])
        self.assertEqual([p["path"] for p in manifest["parts"]], [self.stack.layout.part(n) for n in range(3)])
        self.assertEqual([p["assets"] for p in manifest["parts"]], [4, 4, 1])
        self.assertEqual(sorted(l["asset"]["asset_id"] for l in lines), sorted(r["asset_id"] for r in made))
        self.assertEqual(manifest["bytes"], sum(f["size"] for l in lines for f in l["files"]))

    def test_a_tenant_with_nothing_shown_exports_an_empty_manifest(self):
        self.stack.asset(state="deleted")
        status = self.stack.run()
        self.assertEqual((status["state"], status["assets"], status["files"]), ("complete", 0, 0))
        manifest, lines = self.stack.exported(TENANT, status["export_id"])
        self.assertEqual((manifest["parts"], lines), ([], []))

    def test_seal_refuses_an_export_with_a_page_missing(self):
        for _ in range(3):
            self.stack.asset()
        with mock.patch.object(self.stack.tasks, "PAGE_SIZE", 1):
            started = self.stack.act("start", tenant_id=TENANT)
            ids = {k: started[k] for k in ("tenant_id", "export_id")}
            pages = self.stack.act("plan", **ids)["pages"]
            for page in pages[:-1]:
                self.stack.act("copy", page=page, **ids)
            with self.assertRaises(self.stack.tasks.ExportError):
                self.stack.act("seal", **ids)
            self.stack.act("copy", page=pages[-1], **ids)
            self.stack.act("copy", page=pages[-1], **ids)            # a retried step writes the same part
            self.assertEqual(self.stack.act("seal", **ids), {"status": "complete"})
        manifest = json.loads(self.stack.s3.objects[("mv-exports", self.stack.layout.manifest(
            self.stack.layout.root(TENANT, ids["export_id"])))]["Body"])
        self.assertEqual(manifest["assets"], 3)


if __name__ == "__main__":
    unittest.main()
