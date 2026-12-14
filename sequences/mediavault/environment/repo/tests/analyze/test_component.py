"""The analysis component, role, runbook and sources agree with the function, and keep its promises:

- The two routes go to the PortalAPI through its contribution hook and are the function's.
- The role covers every call and nothing more: its own table, reads of the catalog and the tenants,
  reads of originals with the keys that encrypt them. No write to the catalog, no grant on renditions.
- The function reads only record attributes the catalog documents (docs/data-model.md), writes no
  record, starts nothing, and names no rendition kind.
- The runbook lists every route, error code and action.
"""

from __future__ import annotations

import json
import re
import unittest

from tests.analyze import analyze_env
from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "analyze"
STORE = REPO / "common" / "analysis_store.py"
RUNBOOK = REPO / "docs" / "runbooks" / "analysis.md"


def sources():
    return sorted(SERVICE.glob("*.py")) + [STORE]


class Component(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("analyze")
        self.stack = analyze_env.Stack()

    def tearDown(self):
        self.stack.close()

    def test_routes_are_the_functions(self):
        self.assertEqual({(r["method"], r["path"]) for r in self.component.PORTAL_ROUTES}, set(self.stack.routes.ROUTES))
        self.assertEqual({r["function"] for r in self.component.PORTAL_ROUTES}, {"mv-analyze"})

    def test_the_portal_takes_the_routes(self):
        portal = statics.load_component("portal_api")
        found = portal.contributions()
        routes, revision = found["analyze"]
        self.assertEqual(routes, self.component.PORTAL_ROUTES)
        self.assertIn(f"analyze.{revision}", portal.published_revision(found))
        self.assertLess(self.component.ORDER, portal.ORDER)

    def test_the_hidden_states_are_the_portals(self):
        indexer_env.unload("analyze")
        visibility = indexer_env.load("portal", "visibility")
        try:
            self.assertEqual(self.stack.routes.HIDDEN, visibility.HIDDEN)
        finally:
            indexer_env.unload("portal")


class Role(unittest.TestCase):
    def test_the_role_covers_every_call_and_no_more(self):
        granted = statics.grants("mv-analyze-role")
        store_calls = statics.dynamodb_calls(STORE)
        self.assertEqual({statics.action(c) for c in store_calls}, granted["table/analysis"])
        self.assertEqual(granted["table/assets"], {"dynamodb:GetItem"})
        self.assertEqual(granted["table/tenants"], {"dynamodb:GetItem"})
        self.assertEqual(granted["mv-ingest/tenants/*"], {"s3:GetObject"})
        self.assertEqual(set(granted), {"table/analysis", "table/assets", "table/tenants", "mv-ingest/tenants/*", "key/*"})

    def test_reads_of_encrypted_originals_carry_the_key_grants(self):
        policy = json.loads((REPO / "iam" / "mv-analyze-role.json").read_text())
        aliases = {json.dumps(s.get("Condition")) for s in policy["Statement"] if s["Action"] == ["kms:Decrypt"]}
        self.assertTrue(any("alias/mv-content" in a for a in aliases))
        self.assertTrue(any("alias/mv-tenant-*" in a for a in aliases))

    def test_the_function_reaches_dynamodb_and_s3_only(self):
        for path in sources():
            for found in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", path.read_text()):
                self.assertIn(found[0] or found[1], ("dynamodb", "s3"), path.name)


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        for path in sources():
            self.assertEqual(statics.kind_names_in(path), [], path.name)

    def test_the_record_is_read_never_written(self):
        """Analysis never changes what the pipeline recorded: no transition, no record put, no start of
        a machine, no call of the probe."""
        for path in sources():
            text = path.read_text()
            for forbidden in ("transition(", "put_record(", "assets.create(", "start_render", "stepfunctions",
                              "inspect_media", "mv-probe"):
                self.assertNotIn(forbidden, text, f"{path.name}: {forbidden}")

    def test_record_attributes_read_are_the_catalogs(self):
        """Every attribute the function reads from an asset record is one docs/data-model.md documents
        for the `assets` table: nothing reads a field the pipeline does not write."""
        model = (REPO / "docs" / "data-model.md").read_text().split("## Table `tenants`")[0]
        documented = set(re.findall(r"`([a-z_0-9]+)`", model))
        read = set()
        for path in sorted(SERVICE.glob("*.py")):
            read |= set(re.findall(r"record(?:\.get\(|\[)\"([a-z_0-9]+)\"", path.read_text()))
        self.assertTrue(read, "no record attribute found: the pattern no longer matches the code")
        self.assertEqual(sorted(read - documented), [])

    def test_the_runbook_lists_every_route_error_and_action(self):
        text = RUNBOOK.read_text()
        component = statics.load_component("analyze")
        for route in component.PORTAL_ROUTES:
            self.assertIn(f"{route['method']} {route['path']}", text)
        codes = set()
        for path in SERVICE.glob("*.py"):
            body = path.read_text()
            codes |= set(re.findall(r"(?:ApiError|Refused|ActionError|Unavailable)\((?:\d+, )?\"([a-z_]+)\"", body))
        for code in sorted(codes):
            self.assertIn(f"`{code}`", text, code)
        indexer_env.load("analyze", "actions")
        import actions
        try:
            for action in actions.ACTIONS:
                self.assertIn(f'"action": "{action}"', text, action)
        finally:
            indexer_env.unload("analyze")


if __name__ == "__main__":
    unittest.main()
