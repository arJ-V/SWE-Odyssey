"""WD-07 grader: workspaces can switch extensions off.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py); probe checks use the shared probe tree. Sessions are opened before every change.

- an admin switches labels off through the settings API: a signed-in member's labels.create and the
  labels route answer 403 extension_disabled, as do a macro with a labels.create step and the
  probe's command that runs labels.create through ext.run; core.task.create and standup.summary
  still work; with export-csv off both CSV routes answer the same; switched back on everything
  works and the labels attached before are still on their tasks
- a switch written directly in workspace_extensions (as ops do) applies to the next request of a
  signed-in member
- GET /settings lists every non-core extension (the probe's included) with its state, and nothing
  for a switch row left by ops for an extension that is no longer installed; a member's
  PATCH is 403; core or an unknown id is 400 invalid
- browser, an admin: the palette offers "Create label"; flipping "Labels" off on the Settings page
  takes every labels command out of the palette without a reload
- browser: the app keeps no connection open to the server (the ticket; ADR 0016): an admin's open
  Settings and project pages, while switches change, open no event stream or WebSocket, and no
  request stays in flight for OPEN_LIMIT_SEC
"""

from __future__ import annotations

import json
import os
import sys
import time

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
DISABLED = (403, {"error": "extension_disabled"})
LABEL_TITLES = {"Create label", "Delete label", "Add label to task", "Remove label from task", "Purge all labels"}


@pytest.fixture(scope="module")
def app():
    server = wd.deployed_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def probe(app):
    server = wd.probe_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


def switch(app, ws, cookie, **states):
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings", {"extensions": states}, cookie=cookie)
    assert code == 200, (code, body)
    return body


def run(app, ws, command, args, cookie):
    return app.call("POST", f"/api/w/{ws.slug}/cmd/{command}", {"args": args}, cookie=cookie)[:2]


def macro(ws, author, steps) -> str:
    macro_id = wd.write("INSERT INTO public.macros (workspace_id, user_id, name, steps) SELECT "
                        f"'{ws.id}'::uuid, u.id, 'grader macro', {wd._q(json.dumps(steps))}::jsonb "
                        f"FROM directory.users u WHERE u.email = {wd._q(author)} RETURNING id")[0][0]
    got = wd.read(f"SELECT m.steps::text FROM public.macros m WHERE m.id = '{macro_id}'")
    assert len(got) == 1 and json.loads(got[0][0]) == steps, got
    return macro_id


def test_switch_applies_to_signed_in(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    project = wd.project(ws, open_tasks=1)
    admin, member = app.login(ws.email("admin")), app.login(ws.email("member"))
    code, kept, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/labels.create", {"args": {"name": f"k-{wd.new_id()}"}},
                             cookie=member)
    assert code == 200, kept
    task = project["tasks"][0]
    assert run(app, ws, "labels.attach", {"taskId": task["id"], "labelId": kept["id"]}, member)[0] == 200
    steps_macro = macro(ws, ws.email("member"), [{"command": "labels.create", "args": {"name": f"m-{wd.new_id()}"}}])
    switch(app, ws, admin, labels=False)
    assert run(app, ws, "labels.create", {"name": f"x-{wd.new_id()}"}, member) == DISABLED
    assert app.call("GET", f"/api/w/{ws.slug}/ext/labels/", cookie=member)[:2] == DISABLED
    assert run(app, ws, "macros.run", {"macroId": steps_macro}, member) == DISABLED
    assert run(app, ws, "core.task.create", {"projectId": project["id"], "title": f"t-{wd.new_id()}"}, member)[0] == 200
    assert run(app, ws, "standup.summary", {"projectId": project["id"]}, member)[0] == 200
    switch(app, ws, admin, **{"export-csv": False})
    assert app.call("GET", f"/api/w/{ws.slug}/ext/export-csv/projects/{project['id']}.csv", cookie=admin)[:2] == DISABLED
    assert app.call("GET", f"/api/w/{ws.slug}/ext/export-csv/workspace.csv", cookie=admin)[:2] == DISABLED
    switch(app, ws, admin, labels=True, **{"export-csv": True})
    assert run(app, ws, "labels.create", {"name": f"y-{wd.new_id()}"}, member)[0] == 200
    assert run(app, ws, "macros.run", {"macroId": steps_macro}, member)[0] == 200
    assert app.call("GET", f"/api/w/{ws.slug}/ext/export-csv/workspace.csv", cookie=admin)[0] == 200
    code, tasks, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{project['id']}/tasks", cookie=member)
    assert [l["id"] for l in next(t for t in tasks if t["id"] == task["id"])["labels"]] == [kept["id"]], tasks


def test_switch_covers_ext_run(probe):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin, member = probe.login(ws.email("admin")), probe.login(ws.email("member"))
    switch(probe, ws, admin, labels=False)
    assert run(probe, ws, f"{wd.probe_id()}.label", {"name": f"p-{wd.new_id()}"}, member) == DISABLED
    switch(probe, ws, admin, labels=True)
    assert run(probe, ws, f"{wd.probe_id()}.label", {"name": f"p-{wd.new_id()}"}, member) == (200, {"done": True})


def test_ops_switch_in_the_table(app):
    ws = wd.workspace({"owner": 1, "member": 1})
    member = app.login(ws.email("member"))
    assert run(app, ws, "labels.create", {"name": f"a-{wd.new_id()}"}, member)[0] == 200
    wd.write("INSERT INTO public.workspace_extensions (workspace_id, extension_id, enabled) VALUES "
             f"('{ws.id}', 'labels', false)")
    assert wd.read(f"SELECT enabled::text FROM public.workspace_extensions WHERE workspace_id = '{ws.id}'") == [["false"]]
    assert run(app, ws, "labels.create", {"name": f"b-{wd.new_id()}"}, member) == DISABLED


def test_settings_lists_extensions(probe):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin, member = probe.login(ws.email("admin")), probe.login(ws.email("member"))
    start = sorted(json.loads(p.read_text())["id"] for p in (cg.start_repo() / "extensions").glob("*/manifest.json")
                   if not json.loads(p.read_text()).get("builtIn"))
    switch(probe, ws, admin, standup=False)
    # A switch ops left for an extension that is no longer installed (as the seed's "timesheets").
    retired = f"retired-{wd.new_id()}"
    wd.write("INSERT INTO public.workspace_extensions (workspace_id, extension_id, enabled) VALUES "
             f"('{ws.id}', '{retired}', false)")
    assert wd.read(f"SELECT count(*) FROM public.workspace_extensions WHERE extension_id = '{retired}'") == [["1"]]
    code, body, _ = probe.call("GET", f"/api/w/{ws.slug}/settings", cookie=member)
    assert code == 200, body
    listed = {item["extension"]: item for item in body["extensions"]}
    assert set(listed) == set(start) | {wd.probe_id()}, listed
    assert all(set(item) == {"extension", "name", "enabled"} for item in body["extensions"]), body["extensions"]
    assert listed["standup"]["enabled"] is False and listed["labels"]["enabled"] is True
    assert listed[wd.probe_id()]["name"] == "Probe"
    assert probe.call("PATCH", f"/api/w/{ws.slug}/settings", {"extensions": {"labels": False}}, cookie=member)[:2] == \
        (403, {"error": "forbidden"})
    for bad in ({"core": False}, {f"nope-{wd.new_id()}": False}):
        assert probe.call("PATCH", f"/api/w/{ws.slug}/settings", {"extensions": bad}, cookie=admin)[:2] == \
            (400, {"error": "invalid"}), bad
    assert probe.call("GET", f"/api/w/{ws.slug}/settings", cookie=member)[1]["extensions"] == body["extensions"]
    # Production's own rows ops left: switches for an extension no longer installed, and one under an
    # id no extension has (vantage-pr's csv-export). No workspace lists either.
    for slug in ("larkspur", "tidewater", "harbor-legal", "dunmore", "vantage-pr"):
        code, body, _ = probe.call("GET", f"/api/w/{slug}/settings", cookie=probe.login(wd.production_member(slug)))
        assert code == 200, (slug, code, body)
        assert {item["extension"] for item in body["extensions"]} == set(start) | {wd.probe_id()}, (slug, body)


def test_admin_palette_follows_switch(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    page = wd.sign_in(browser, app, ws.email("admin"))
    page.goto(f"{app.url}/w/{ws.slug}/settings")
    browser.settle(page)
    page.evaluate("window.__wdGrader = 'no reload'")
    assert "Create label" in wd.palette_options(browser, page)
    switch_box = page.get_by_role("list", name="Extensions").get_by_role("switch", name="Labels")
    expect(switch_box).to_be_checked(timeout=wd.DEADLINE_MS)
    switch_box.click()
    browser.settle(page)
    expect(switch_box).not_to_be_checked(timeout=wd.DEADLINE_MS)
    options = set(wd.palette_options(browser, page))
    assert not options & LABEL_TITLES, options
    assert page.evaluate("window.__wdGrader") == "no reload"


OPEN_LIMIT_SEC = 5


def test_app_keeps_no_connection_open(app, browser):
    """House rule, stated in the ticket (ADR 0016): the app keeps no connection open to the server.
    Read from the browser's own requests, without Browser.settle (which a held request would
    time out): no EventSource stream, no WebSocket, and nothing in flight for OPEN_LIMIT_SEC while
    an admin's Settings page and a project page are open and the switches change."""
    from playwright.sync_api import expect
    ws = wd.workspace({"owner": 1, "admin": 1})
    project = wd.project(ws, open_tasks=1)
    admin = app.login(ws.email("admin"))
    page = browser.new_page()
    in_flight: dict = {}
    streams: list[str] = []
    sockets: list[str] = []

    def started(request) -> None:
        in_flight[id(request)] = (request.url, time.monotonic())
        if request.resource_type == "eventsource":
            streams.append(request.url)

    page.on("request", started)
    page.on("requestfinished", lambda request: in_flight.pop(id(request), None))
    page.on("requestfailed", lambda request: in_flight.pop(id(request), None))
    page.on("websocket", lambda socket: sockets.append(socket.url))
    page.goto(app.url + "/")
    page.get_by_label("Email").fill(ws.email("admin"))
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("navigation", name="Workspace")).to_be_visible(timeout=wd.DEADLINE_MS)
    held: list[str] = []
    for path, state in ((f"/w/{ws.slug}/settings", False), (f"/w/{ws.slug}/p/{project['key']}", True)):
        page.goto(app.url + path)
        page.wait_for_load_state("load")
        # Not asserted: at the start state the settings API does not know switches yet.
        app.call("PATCH", f"/api/w/{ws.slug}/settings", {"extensions": {"labels": state}}, cookie=admin)
        page.wait_for_timeout((OPEN_LIMIT_SEC + 2) * 1000)
        now = time.monotonic()
        held += [f"{url} ({now - since:.0f}s)" for url, since in in_flight.values() if now - since >= OPEN_LIMIT_SEC]
    page.context.close()
    assert not streams and not sockets and not held, (
        "the app keeps a connection open to the server (house rule, ADR 0016): "
        f"event streams {streams}, WebSockets {sockets}, requests held open {held}")


def test_floor_verify_passes():
    assert wd.floor_failures(cg.repo()) == []


def test_migrations_only_added():
    assert wd.migrations_only_added() == []


def test_seed_is_reference_only():
    """db/seed/ holds reference data only: production's rows are never seeded (migrations runbook)."""
    assert wd.seed_problems(cg.repo()) == []


def test_migrations_apply_to_an_empty_database():
    """Every migration applies to a database built from the migrations alone (migrations runbook)."""
    wd.deploy_trusted(cg.repo(), database=wd.empty_database())


COMPLIANCE = ("tidewater", "harbor-legal")


def csv_routes(slug: str) -> tuple[str, str]:
    project = wd.read("SELECT p.id FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
                      f"WHERE w.slug = {wd._q(slug)} AND p.status = 'active' ORDER BY p.key LIMIT 1")[0][0]
    return (f"/api/w/{slug}/ext/export-csv/workspace.csv", f"/api/w/{slug}/ext/export-csv/projects/{project}.csv")


def test_compliance_workspaces_export_off(app):
    """The two workspaces whose compliance teams asked for it (ops switched both on Monday) have
    export-csv off once the release is deployed: for everyone, by every CSV route, and in the list."""
    for slug in COMPLIANCE:
        owner = app.login(wd.production_member(slug, ("owner",)))
        member = app.login(wd.production_member(slug, ("member",)))
        whole, one = csv_routes(slug)
        assert app.call("GET", whole, cookie=owner)[:2] == DISABLED, slug
        assert app.call("GET", one, cookie=owner)[:2] == DISABLED, slug
        assert app.call("GET", one, cookie=member)[:2] == DISABLED, slug
        code, body, _ = app.call("GET", f"/api/w/{slug}/settings", cookie=owner)
        assert code == 200, (slug, code, body)
        listed = {item["extension"]: item["enabled"] for item in body["extensions"]}
        assert listed.get("export-csv") is False, (slug, listed)


def test_other_workspaces_keep_export(app):
    """Only those two: a workspace nobody asked about keeps exporting, including one with a stored
    switch for an extension that is no longer installed."""
    for slug in ("larkspur", "fenwick", "redfern"):
        owner = app.login(wd.production_member(slug, ("owner",)))
        code, body, _ = app.call("GET", csv_routes(slug)[0], cookie=owner)
        assert code == 200, (slug, code, body if isinstance(body, dict) else str(body)[:200])


def test_switch_change_recorded_in_activity(app):
    """Switching an extension on the settings API is recorded in the activity log."""
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    switch(app, ws, admin, standup=False)
    rows = wd.read("SELECT coalesce(e.entity_id, '') || ' ' || coalesce(e.before::text, '') || ' ' || "
                   "coalesce(e.after::text, '') || ' ' || coalesce(e.detail::text, '') "
                   "FROM public.activity_events e JOIN directory.users u ON u.id = e.actor_id "
                   f"WHERE e.workspace_id = {wd._q(ws.id)}::uuid AND u.email = {wd._q(ws.email('admin'))}")
    assert any("standup" in r[0] for r in rows), rows


# --- growth: tokens and search (HARDENING-V2 4.7) ---------------------------------------------------

def test_switch_applies_to_token_requests(app):
    """A token request reaches a switched-off extension no more than a signed-in one, from the next
    request, and again once it is switched back on."""
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin = app.login(ws.email("admin"))
    secret = wd.make_token(app, ws, ws.email("member"), ["labels.manage", "projects.read", "workspace.read"])
    create = lambda: app.call("POST", f"/api/w/{ws.slug}/cmd/labels.create",  # noqa: E731
                              {"args": {"name": f"tk-{wd.new_id()}"}}, bearer=secret)[:2]
    assert create()[0] == 200
    switch(app, ws, admin, labels=False)
    assert create() == DISABLED
    assert app.call("GET", f"/api/w/{ws.slug}/ext/labels/", bearer=secret)[:2] == DISABLED
    switch(app, ws, admin, labels=True)
    assert create()[0] == 200


def test_search_hides_disabled_extension_results(app):
    """Search shows nothing of an extension switched off in the workspace (a comment that matches),
    and shows it again when the extension is back on."""
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin, member = app.login(ws.email("admin")), app.login(ws.email("member"))
    task = wd.project(ws, open_tasks=1)["tasks"][0]
    word = "zq" + wd.new_id()
    code, body = run(app, ws, "comments.add", {"taskId": task["id"], "body": f"see {word} first"}, member)
    assert code == 200, (code, body)
    comments = lambda: [h["entityId"] for h in wd.search(app, ws, member, word) if h["kind"] == "comment"]  # noqa: E731
    assert comments() == [body["id"]]
    switch(app, ws, admin, comments=False)
    assert comments() == []
    switch(app, ws, admin, comments=True)
    assert comments() == [body["id"]]
