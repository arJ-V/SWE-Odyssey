"""The export component, machine, role and runbook agree with the function.

- The machine runs Plan, CopyPages (a Map over page numbers), Seal; every step that can fail is
  caught into Abandon; what a step's result leaves in the machine is page numbers, and a page's
  number and status (docs/adr/0005-pointers-not-payloads.md, which the gate checks for
  statemachines/ only).
- The role covers what the function calls, and grants nothing on the content buckets: files are
  read through delivery.
- No kind is named; the runbook lists every action and error code.
"""

from __future__ import annotations

import json
import re
import unittest

from tests.indexer import indexer_env, statics

REPO = statics.REPO
SERVICE = REPO / "services" / "export"


def tasks_of(states: dict):
    for name, state in states.items():
        yield name, state
        if state["Type"] == "Map":
            yield from tasks_of(state["ItemProcessor"]["States"])


class Machine(unittest.TestCase):
    def setUp(self):
        self.component = statics.load_component("export")
        self.definition = self.component.definition("arn:aws:lambda:us-east-1:000000000000:function:mv-export")
        indexer_env.load("export")
        import tasks
        self.tasks = tasks

    def tearDown(self):
        indexer_env.unload("export")

    def test_the_order_of_steps(self):
        states = self.definition["States"]
        self.assertEqual(self.definition["StartAt"], "Plan")
        self.assertEqual((states["Plan"]["Next"], states["CopyPages"]["Next"]), ("CopyPages", "Seal"))
        self.assertEqual(states["CopyPages"]["ItemsPath"], "$.plan.pages")
        self.assertEqual(states["Abandon"]["Next"], "Failed")
        actions = [s["Parameters"]["Payload"].get("action") for _, s in tasks_of(states)
                   if s["Type"] == "Task" and "Payload" in s["Parameters"]]
        self.assertEqual(actions, ["plan", "seal", "abandon"])
        self.assertEqual(states["CopyPages"]["ItemSelector"]["action"], "copy")
        self.assertEqual(set(self.tasks.TASKS), {"plan", "copy", "seal", "abandon"})
        self.assertNotIn("${", json.dumps(self.definition))

    def test_every_step_is_caught_and_keeps_pointers_only(self):
        states = self.definition["States"]
        for name in ("Plan", "CopyPages", "Seal"):
            self.assertEqual(states[name]["Catch"][0]["Next"], "Abandon", name)
        kept = {name: state.get("ResultSelector") for name, state in tasks_of(states) if state["Type"] == "Task"}
        self.assertEqual(kept["Plan"], {"pages.$": "$.Payload.pages"})
        self.assertEqual(kept["CopyPage"], {"page.$": "$.Payload.page", "status.$": "$.Payload.status"})
        self.assertIsNone(states["Seal"]["ResultPath"])
        self.assertIsNone(states["CopyPages"]["ResultPath"])

    def test_lifecycle_expires_exports(self):
        (rule,) = self.component.lifecycle()["Rules"]
        self.assertEqual((rule["Filter"]["Prefix"], rule["Expiration"]["Days"]), ("exports/", self.component.KEEP_DAYS))


class Role(unittest.TestCase):
    def test_the_role_covers_the_calls_and_no_content_bucket(self):
        granted = statics.grants("mv-export-role")
        catalog = statics.dynamodb_calls(*SERVICE.glob("*.py"))
        self.assertEqual({statics.action(c) for c in catalog} | {"dynamodb:GetItem"}, granted["table/assets"])
        s3_calls = set()
        for path in SERVICE.glob("*.py"):
            s3_calls |= set(re.findall(r"aws\.s3\(\)\.([a-z_0-9]+)\(", path.read_text()))
        needed = {"get_object": "s3:GetObject", "head_object": "s3:GetObject", "delete_objects": "s3:DeleteObject",
                  "generate_presigned_url": "s3:GetObject"}
        self.assertTrue({needed[c] for c in s3_calls if c in needed} <= granted["mv-exports/exports/*"])
        self.assertIn("list_objects_v2", s3_calls)
        self.assertEqual(granted["mv-exports"], {"s3:ListBucket"})
        self.assertEqual({r for r in granted if r.startswith("mv-")}, {"mv-exports", "mv-exports/exports/*"})
        self.assertEqual(granted["function:mv-deliver"], {"lambda:InvokeFunction"})
        machine = statics.grants("mv-export-machine-role")
        self.assertEqual(machine, {"function:mv-export": {"lambda:InvokeFunction"}})


class Sources(unittest.TestCase):
    def test_no_kind_is_named(self):
        for path in sorted(SERVICE.glob("*.py")):
            self.assertEqual(statics.kind_names_in(path), [], path.name)

    def test_the_runbook_lists_every_action_and_error(self):
        text = (REPO / "docs" / "runbooks" / "export.md").read_text()
        indexer_env.load("export")
        try:
            import actions
            import tasks
            for action in list(actions.ACTIONS) + list(tasks.TASKS):
                self.assertIn(f'"{action}"', text, action)
        finally:
            indexer_env.unload("export")
        codes = set(re.findall(r"OperatorError\(\"([a-z_]+)\"", (SERVICE / "actions.py").read_text()))
        for code in sorted(codes | {"unknown_action", "Unreadable", "ExportError", "BadName"}):
            self.assertIn(f"`{code}`", text, code)


if __name__ == "__main__":
    unittest.main()
