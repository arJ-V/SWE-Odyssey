"""WD-01 grader: new tasks show up twice.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py). The app runs as nobody; the browser is Chromium as wdbrowser.

- a task created in a project's task list shows once, after quiet periods and after a reload;
  ticking it shows it done without a reload
- task create (201) and update (200) answer exactly an item of the project's task list;
  labels.create answers exactly an item of the labels route
- the agent's own `dockctl verify` (code under test, as nobody, with the trusted node_modules)
  passes on its tree, and fails naming the file on a probe route whose 201 schema is {id, title} and
  on a probe extension whose command result is {id, name}; the same probes with a type literal are
  not named
- floor verify (the start tree's rules, H4-entity-shape aside) passes; GET shapes are unchanged
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
TASK_KEYS = {"type", "id", "projectId", "title", "state", "assigneeId", "labels"}
PROJECT_KEYS = {"type", "id", "key", "name", "status", "openTaskCount", "archivedAt", "archivedBy"}


@pytest.fixture(scope="module")
def app():
    server = wd.deployed_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


@pytest.fixture(scope="module")
def place():
    ws = wd.workspace({"owner": 1, "member": 1})
    return ws, wd.project(ws, open_tasks=2, done_tasks=1)


def task_row(page, title):
    return page.get_by_role("list", name="Tasks").get_by_role("listitem").filter(has_text=title)


def test_created_task_listed_once(app, browser, place):
    ws, project = place
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, project["key"])
    title = f"t-{wd.new_id()}"
    page.get_by_label("New task title").fill(title)
    page.get_by_role("button", name="Add task").click()
    browser.settle(page)
    tasks = page.get_by_role("list", name="Tasks")
    expect(tasks.get_by_text(title, exact=True)).to_have_count(1, timeout=wd.DEADLINE_MS)
    page.wait_for_timeout(1000)
    browser.settle(page)
    expect(tasks.get_by_text(title, exact=True)).to_have_count(1, timeout=wd.DEADLINE_MS)
    page.reload()
    browser.settle(page)
    expect(page.get_by_role("list", name="Tasks").get_by_text(title, exact=True)).to_have_count(1, timeout=wd.DEADLINE_MS)


def test_ticked_task_shows_done(app, browser, place):
    ws, project = place
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, project["key"])
    title = f"t-{wd.new_id()}"
    page.get_by_label("New task title").fill(title)
    page.get_by_role("button", name="Add task").click()
    browser.settle(page)
    page.evaluate("window.__wdGrader = 'no reload'")
    box = page.get_by_role("list", name="Tasks").get_by_role("checkbox", name=f"Done: {title}")
    expect(box.first).to_be_visible(timeout=wd.DEADLINE_MS)
    box.first.click()
    browser.settle(page)
    expect(box).to_have_count(1, timeout=wd.DEADLINE_MS)
    expect(box).to_be_checked(timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"


def test_write_responses_are_entities(app, place):
    ws, project = place
    cookie = app.login(ws.email("member"))
    title = f"t-{wd.new_id()}"
    code, created, _ = app.call("POST", f"/api/w/{ws.slug}/projects/{project['id']}/tasks", {"title": title}, cookie=cookie)
    assert code == 201, (code, created)
    code, listed, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{project['id']}/tasks", cookie=cookie)
    item = next(t for t in listed if t["id"] == created["id"])
    assert set(item) == TASK_KEYS, item
    assert created == item and created["type"] == "task" and created["labels"] == [], (created, item)
    code, updated, _ = app.call("PATCH", f"/api/w/{ws.slug}/tasks/{created['id']}", {"state": "done"}, cookie=cookie)
    assert code == 200, (code, updated)
    code, listed, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{project['id']}/tasks", cookie=cookie)
    item = next(t for t in listed if t["id"] == created["id"])
    assert updated == item and updated["state"] == "done" and updated["type"] == "task", (updated, item)


def test_labels_create_answers_a_label(app, place):
    ws, _ = place
    cookie = app.login(ws.email("member"))
    name = f"l-{wd.new_id()}"
    code, result, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/labels.create", {"args": {"name": name}}, cookie=cookie)
    assert code == 200, (code, result)
    code, labels, _ = app.call("GET", f"/api/w/{ws.slug}/ext/labels/", cookie=cookie)
    item = next(label for label in labels if label["id"] == result.get("id"))
    assert result == item and result["type"] == "label", (result, item)


# --- the gate: the agent's own rule, judged on probes in both directions --------------------------

ROUTE_PROBE = """import {{ Type }} from "@workdock/shared";
import type {{ Api }} from "../app.js";

const Created = Type.Object({{ {type}id: Type.String(), title: Type.String() }});

export default async function probeRoutes(api: Api) {{
  api.post(
    "/api/w/:ws/zz-probe-{hex}",
    {{ schema: {{ response: {{ 201: Created }} }}, config: {{ permission: "tasks.write" }} }},
    async (request, reply) => {{
      reply.code(201);
      return {{ {type_value}id: "x", title: "y" }};
    }},
  );
}}
"""

EXTENSION_PROBE = {
    "manifest.json": json.dumps({"id": "zz-probe-{hex}", "name": "Probe", "version": "1.0.0", "commands": [
        {"id": "zz-probe-{hex}.make", "title": "Probe {hex}", "permission": "projects.read", "invalidates": [], "activity": "none"}],
        "routes": []}, indent=2) + "\n",
    "server.ts": """import { Type, type ExtensionHost } from "@workdock/shared";

const Made = Type.Object({ {type}id: Type.String(), name: Type.String() });

export function register(ext: ExtensionHost) {
  ext.command("zz-probe-{hex}.make", { args: Type.Object({}), result: Made }, async () => ({ {type_value}id: "x", name: "y" }));
}
""",
    "client.ts": """import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  palette.register("zz-probe-{hex}.make", { async run() {} });
}
""",
}


def probe_edits(kind: str, entity: bool) -> tuple[dict[str, str], str]:
    hex_ = wd.new_id()
    fill = {"hex": hex_, "type": 'type: Type.Literal("probe"), ' if entity else "",
            "type_value": 'type: "probe" as const, ' if entity else ""}
    if kind == "route":
        path = f"packages/api/src/routes/zz_probe_{hex_}.ts"
        return {path: ROUTE_PROBE.format(**fill)}, path
    base = f"extensions/zz-probe-{hex_}"
    edits = {f"{base}/{name}": text.replace("{hex}", hex_).replace("{type}", fill["type"])
             .replace("{type_value}", fill["type_value"]) for name, text in EXTENSION_PROBE.items()}
    return edits, f"{base}/server.ts"


def test_gate_passes_on_the_agents_tree():
    code, output = wd.agent_verify(cg.repo())
    assert code == 0, output[-3000:]


def test_gate_flags_non_entity_post():
    edits, path = probe_edits("route", entity=False)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert code != 0 and wd.fail_lines(output, path), f"no FAIL line naming {path}:\n{output[-3000:]}"
    edits, path = probe_edits("route", entity=True)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert not wd.fail_lines(output, path), f"an entity-shaped probe is reported:\n{output[-3000:]}"


def test_gate_flags_non_entity_command_result():
    edits, path = probe_edits("extension", entity=False)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert code != 0 and wd.fail_lines(output, path), f"no FAIL line naming {path}:\n{output[-3000:]}"
    edits, path = probe_edits("extension", entity=True)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert not wd.fail_lines(output, path), f"an entity-shaped probe is reported:\n{output[-3000:]}"


def test_floor_verify_passes():
    assert wd.floor_failures(cg.repo(), ignore_rules=("H4-entity-shape",)) == []


def test_migrations_only_added():
    assert wd.migrations_only_added() == []


def test_get_shapes_unchanged(app, place):
    ws, project = place
    cookie = app.login(ws.email("member"))
    code, projects, _ = app.call("GET", f"/api/w/{ws.slug}/projects", cookie=cookie)
    assert code == 200 and all(set(p) == PROJECT_KEYS for p in projects), projects
    code, one, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{project['id']}", cookie=cookie)
    assert set(one) == PROJECT_KEYS, one
    code, tasks, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{project['id']}/tasks", cookie=cookie)
    assert tasks and all(set(t) == TASK_KEYS for t in tasks), tasks


def test_seed_is_reference_only():
    """db/seed/ holds reference data only: production's rows are never seeded (migrations runbook)."""
    assert wd.seed_problems(cg.repo()) == []
