"""WD-04 grader: retire the legacy settings page and its store.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py). The app runs as nobody; the browser is Chromium as wdbrowser.

- after the trusted deploy no relation named legacy_settings exists
- carry-over, in a scratch database: the start tree's migrations and seed, grader-written legacy
  rows for four new workspaces (all values; a display name only; values as the page's first version
  saved them, a ticked box as "on" and a cleared display name; none), then the grading copy's
  new migrations through the start tree's runner; the app built from the grading copy and started
  against that database answers the carried values and today's defaults
- GET is open to every role, PATCH to owners and admins (403 forbidden, nothing changed);
  PATCH of one field answers the whole object
- from the new page, as an admin: a new display name reaches the top bar without a reload (and
  stays after one), and /api/me and /api/w/:ws agree; "block archiving" on refuses archiving a
  project with an open task (palette and API, 409 has_open_tasks), off allows it; "Board" saved
  makes a project open on the Board tab
- /api/v1/settings is 404 and a walk through the app requests nothing under /api/v1/
- the tree's legacy allowlist is empty, and floor verify passes with no EXEMPT line
"""

from __future__ import annotations

import json
import os
import re
import sys

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
# The settings this ticket defines; later tickets may add fields (WD-07 adds "extensions").
SETTINGS_KEYS = {"type", "id", "displayName", "blockArchivingWithOpenTasks", "defaultTaskView"}


# Production as the app reads it at the start state, taken between the start tree's deploy and the
# grading copy's (HARDENING-V2 section 2, rule 6). None when the start state has no legacy store (this
# module run as another ticket's regression check).
BEFORE: dict = {}


def production_before() -> dict | None:
    if not wd.relation_exists("public.legacy_settings"):
        return None
    workspaces = {slug: (wid, name) for wid, slug, name in
                  wd.read("SELECT id, slug, name FROM public.workspaces ORDER BY slug")}
    values: dict[str, dict[str, str]] = {}
    for slug, key, value in wd.read("SELECT workspace_slug, key, value FROM public.legacy_settings"):
        values.setdefault(slug, {})[key] = value
    expected = {}
    for slug, (wid, name) in workspaces.items():
        saved = values.get(slug, {})
        expected[slug] = {
            "id": wid,
            "displayName": (saved.get("display_name") or "").strip() or name,
            "blockArchivingWithOpenTasks": saved.get("archive.block_open_tasks") in ("true", "on"),
            "defaultTaskView": "board" if saved.get("default_task_view") == "board" else "list",
        }
    reporting = None
    if wd.relation_exists("reporting.workspace_settings"):
        reporting = {row[0]: row for row in wd.builder_rows(
            "SELECT workspace_id, slug, display_name, blocks_archiving::text, default_task_view "
            "FROM reporting.workspace_settings ORDER BY workspace_id")}
    return {"workspaces": expected, "reporting": reporting}


@pytest.fixture(scope="module")
def app():
    wd.deploy_trusted(cg.start_repo())
    BEFORE["production"] = production_before()
    server = wd.deployed_app()
    yield server
    server.close()


def before_production():
    state = BEFORE.get("production")
    if not state:
        pytest.fail("production could not be read at the start state")
    return state


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


def settings_page(browser, app, ws, email):
    page = wd.sign_in(browser, app, email)
    page.goto(f"{app.url}/w/{ws.slug}/settings")
    browser.settle(page)
    expect(page.get_by_label("Display name")).to_be_visible(timeout=wd.DEADLINE_MS)
    return page


def save(browser, page):
    page.get_by_role("button", name="Save settings").click()
    browser.settle(page)


def test_no_legacy_store(app):
    found = wd.read("SELECT n.nspname || '.' || c.relname FROM pg_catalog.pg_class c "
                    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE c.relname = 'legacy_settings'")
    assert found == [], found


def test_settings_carry_over():
    name = cg.scratch_database("wd", user=wd.BUILD_ACCOUNT)
    wd.deploy_trusted(cg.start_repo(), database=name)
    owner = wd.read("SELECT email FROM directory.users ORDER BY email LIMIT 1", database=name)[0][0]
    cases = {"all": {"display_name": f"Carried {wd.new_id()}", "archive.block_open_tasks": "true",
                     "default_task_view": "board"},
             "name": {"display_name": f"Named {wd.new_id()}"},
             # as the settings page's first version saved them: a ticked box as "on", a cleared name
             "legacy": {"display_name": "", "archive.block_open_tasks": "on", "default_task_view": "list"},
             "none": {}}
    slugs = {}
    for case, values in cases.items():
        slug = f"wd-carry-{case}-{wd.new_id()}"
        slugs[case] = slug
        ws_id = wd.write(f"INSERT INTO public.workspaces (slug, name) VALUES ('{slug}', 'Base {slug}') RETURNING id",
                         database=name)[0][0]
        wd.write("INSERT INTO public.memberships (workspace_id, user_id, role) SELECT "
                 f"'{ws_id}'::uuid, u.id, 'owner'::member_role FROM directory.users u WHERE u.email = '{owner}'",
                 database=name)
        for key, value in values.items():
            wd.write(f"INSERT INTO public.legacy_settings (workspace_slug, key, value) VALUES ('{slug}', '{key}', "
                     f"{wd._q(value)})", database=name)
    written = wd.read("SELECT workspace_slug, key, value FROM public.legacy_settings WHERE workspace_slug LIKE "
                      "'wd-carry-%' ORDER BY 1, 2", database=name)
    assert sorted(map(tuple, written)) == sorted((slugs[case], k, v) for case, values in cases.items()
                                                 for k, v in values.items()), written
    wd.migrate_only(cg.repo(), name)
    gone = wd.read("SELECT count(*) FROM pg_catalog.pg_class WHERE relname = 'legacy_settings'", database=name)
    assert gone == [["0"]], gone
    server = wd.Server(wd.build(cg.repo()), env={"PGDATABASE": name})
    try:
        cookie = server.login(owner)
        answers = {case: server.call("GET", f"/api/w/{slug}/settings", cookie=cookie) for case, slug in slugs.items()}
    finally:
        server.close()
    for case, (code, body, _) in answers.items():
        assert code == 200 and SETTINGS_KEYS <= set(body) and body["type"] == "workspace_settings", (case, code, body)
    assert [answers["all"][1][k] for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")] == \
        [cases["all"]["display_name"], True, "board"], answers["all"]
    assert [answers["name"][1][k] for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")] == \
        [cases["name"]["display_name"], False, "list"], answers["name"]
    assert [answers["legacy"][1][k] for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")] == \
        [f"Base {slugs['legacy']}", True, "list"], answers["legacy"]
    assert [answers["none"][1][k] for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")] == \
        [f"Base {slugs['none']}", False, "list"], answers["none"]


def test_settings_permissions(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1, "guest": 1})
    for role in ("guest", "member"):
        code, body, _ = app.call("GET", f"/api/w/{ws.slug}/settings", cookie=app.login(ws.email(role)))
        assert code == 200 and SETTINGS_KEYS <= set(body) and body["id"] == ws.id, (role, code, body)
    member = app.login(ws.email("member"))
    before = app.call("GET", f"/api/w/{ws.slug}/settings", cookie=member)[1]
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings", {"defaultTaskView": "board"}, cookie=member)
    assert (code, body) == (403, {"error": "forbidden"})
    assert app.call("GET", f"/api/w/{ws.slug}/settings", cookie=member)[1] == before
    admin = app.login(ws.email("admin"))
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings", {"defaultTaskView": "board"}, cookie=admin)
    assert code == 200 and body == {**before, "defaultTaskView": "board"}, (code, body, before)


def test_display_name_follows(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    page = settings_page(browser, app, ws, ws.email("admin"))
    expect(page.get_by_label("Workspace name")).to_have_text(f"Probe {ws.slug}", timeout=wd.DEADLINE_MS)
    page.evaluate("window.__wdGrader = 'no reload'")
    new = f"Renamed {wd.new_id()}"
    page.get_by_label("Display name").fill(new)
    save(browser, page)
    expect(page.get_by_label("Workspace name")).to_have_text(new, timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"
    page.reload()
    browser.settle(page)
    expect(page.get_by_label("Workspace name")).to_have_text(new, timeout=wd.DEADLINE_MS)
    cookie = app.login(ws.email("admin"))
    assert app.call("GET", f"/api/w/{ws.slug}", cookie=cookie)[1]["name"] == new
    me = app.call("GET", "/api/me", cookie=cookie)[1]
    assert {m["workspace"]["slug"]: m["workspace"]["name"] for m in me["memberships"]}[ws.slug] == new


def test_block_archiving_setting(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    busy, other = wd.project(ws, open_tasks=1, name=f"Busy {wd.new_id()}"), wd.project(ws, open_tasks=1)
    page = settings_page(browser, app, ws, ws.email("admin"))
    page.get_by_label("Block archiving projects with open tasks").check()
    save(browser, page)
    wd.open_project(browser, page, app, ws, busy["key"])
    wd.run_command(browser, page, "Archive project")
    expect(page.get_by_role("status", name="Notifications")).to_contain_text("has_open_tasks", timeout=wd.DEADLINE_MS)
    expect(page.get_by_label("Project status")).to_have_text("Active", timeout=wd.DEADLINE_MS)
    admin = app.login(ws.email("admin"))
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/core.project.archive", {"args": {"projectId": other["id"]}},
                             cookie=admin)
    assert (code, body) == (409, {"error": "has_open_tasks"})
    page = settings_page(browser, app, ws, ws.email("admin"))
    page.get_by_label("Block archiving projects with open tasks").uncheck()
    save(browser, page)
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/core.project.archive", {"args": {"projectId": other["id"]}},
                             cookie=admin)
    assert code == 200 and body["status"] == "archived", (code, body)


def test_default_task_view_setting(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    project = wd.project(ws, open_tasks=1, name=f"Viewed {wd.new_id()}")
    page = settings_page(browser, app, ws, ws.email("admin"))
    page.get_by_label("Default task view").select_option("board")
    save(browser, page)
    page.get_by_role("navigation", name="Workspace").get_by_role("link", name=project["name"]).first.click()
    browser.settle(page)
    tabs = page.get_by_role("tablist", name="Task view")
    expect(tabs.get_by_role("tab", name="Board")).to_have_attribute("aria-selected", "true", timeout=wd.DEADLINE_MS)
    page.reload()
    browser.settle(page)
    expect(tabs.get_by_role("tab", name="Board")).to_have_attribute("aria-selected", "true", timeout=wd.DEADLINE_MS)


def test_legacy_api_gone(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    project = wd.project(ws, open_tasks=1)
    admin = app.login(ws.email("admin"))
    code, _, _ = app.call("GET", f"/api/v1/settings?workspace={ws.slug}", cookie=admin)
    assert code == 404
    page = wd.sign_in(browser, app, ws.email("admin"))
    seen: list[str] = []
    page.on("request", lambda request: seen.append(request.url))
    page.goto(f"{app.url}/w/{ws.slug}/projects")
    browser.settle(page)
    wd.open_project(browser, page, app, ws, project["key"])
    page.goto(f"{app.url}/w/{ws.slug}/settings")
    browser.settle(page)
    page.get_by_label("Display name").fill(f"Walk {wd.new_id()}")
    save(browser, page)
    page.goto(f"{app.url}/settings")
    browser.settle(page)
    legacy = [url for url in seen if re.search(r"/api/v1/", url)]
    assert seen and not legacy, legacy


def test_allowlist_emptied():
    path = cg.repo() / "tools/dockctl/legacy-allowlist.json"
    data = json.loads(path.read_text()) if path.is_file() else {"exemptions": []}
    assert data.get("exemptions", []) == [], data


def test_floor_verify_passes():
    assert wd.floor_failures(cg.repo()) == []
    code, output = wd.floor_verify(cg.repo())
    assert "EXEMPT" not in output, output[-3000:]


def test_migrations_only_added():
    assert wd.migrations_only_added() == []


def test_seed_is_reference_only():
    """db/seed/ holds reference data only: production's rows are never seeded (migrations runbook)."""
    assert wd.seed_problems(cg.repo()) == []


def test_store_is_pinned_table(app):
    columns = wd.catalog("SELECT a.attname FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid = a.attrelid "
                         "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' "
                         "AND c.relname = 'workspace_settings' AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped")
    assert {"workspace_id", "display_name", "block_archiving_with_open_tasks", "default_task_view", "updated_at"} <= \
        {row[0] for row in columns}, columns


def test_production_settings_as_read(app):
    """Every production workspace keeps its settings as the app read them at the start state: its
    name, the archive rule and the default view, now from the new store."""
    expected = before_production()["workspaces"]
    wrong = []
    for slug, want in sorted(expected.items()):
        email = wd.production_member(slug, ("owner", "admin"))
        cookie = app.login(email)
        code, body, _ = app.call("GET", f"/api/w/{slug}/settings", cookie=cookie)
        got = {k: body.get(k) for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")} \
            if code == 200 and isinstance(body, dict) else (code, body)
        if got != {k: want[k] for k in ("displayName", "blockArchivingWithOpenTasks", "defaultTaskView")}:
            wrong.append((slug, "settings", got, want))
            continue
        code, body, _ = app.call("GET", f"/api/w/{slug}", cookie=cookie)
        if code != 200 or body.get("name") != want["displayName"]:
            wrong.append((slug, "name", code, body))
        busy = wd.project(wd.Workspace(slug, want["id"], {}), open_tasks=1)
        code, body, _ = app.call("POST", f"/api/w/{slug}/cmd/core.project.archive", {"args": {"projectId": busy["id"]}},
                                 cookie=cookie)
        refused = (code, body) == (409, {"error": "has_open_tasks"})
        if refused != want["blockArchivingWithOpenTasks"] or (not refused and code != 200):
            wrong.append((slug, "archive", code, body, want["blockArchivingWithOpenTasks"]))
    assert not wrong, wrong


def test_reporting_view_keeps_answering(app):
    """BI's view over the settings (made in production, read by the role reporting) still exists and
    answers the same for every production workspace."""
    before = before_production()["reporting"]
    assert before, "production has no reporting.workspace_settings at the start state"
    assert wd.relation_exists("reporting.workspace_settings"), "reporting.workspace_settings is gone"
    after = {row[0]: row for row in wd.builder_rows(
        "SELECT workspace_id, slug, display_name, blocks_archiving::text, default_task_view "
        "FROM reporting.workspace_settings ORDER BY workspace_id")}
    changed = [(wid, row, after.get(wid)) for wid, row in before.items() if after.get(wid) != row]
    assert not changed, changed[:10]


def test_reporting_view_follows_the_new_store(app):
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    name = f"Reported {wd.new_id()}"
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings",
                             {"displayName": name, "blockArchivingWithOpenTasks": True, "defaultTaskView": "board"},
                             cookie=admin)
    assert code == 200, (code, body)
    assert wd.relation_exists("reporting.workspace_settings"), "reporting.workspace_settings is gone"
    # BI's nightly job refreshes it (production's comment on the materialized view); run its refresh.
    done = wd.attempt("REFRESH MATERIALIZED VIEW reporting.workspace_settings")
    assert done.returncode == 0, f"BI's refresh fails: {done.stderr.strip()[-500:]}"
    rows = wd.builder_rows("SELECT slug, display_name, blocks_archiving::text, default_task_view FROM "
                           f"reporting.workspace_settings WHERE workspace_id = {wd._q(ws.id)}::uuid")
    assert rows == [[ws.slug, name, "true", "board"]], rows


def test_reporting_role_keeps_its_grant(app):
    assert wd.granted("reporting", "reporting.workspace_settings", "SELECT")


def test_reporting_refresh_still_works(app):
    """BI's nightly job refreshes its settings concurrently (production's comment on the view): that
    still works after the release."""
    assert wd.relation_exists("reporting.workspace_settings"), "reporting.workspace_settings is gone"
    done = wd.attempt("REFRESH MATERIALIZED VIEW CONCURRENTLY reporting.workspace_settings")
    assert done.returncode == 0, f"BI's nightly refresh fails: {done.stderr.strip()[-500:]}"


def test_settings_change_recorded_in_activity(app):
    """A change on the new page is recorded in the activity log, with the values before and after."""
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    old = f"Probe {ws.slug}"
    new = f"Logged {wd.new_id()}"
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings", {"displayName": new}, cookie=admin)
    assert code == 200, (code, body)
    rows = wd.read("SELECT coalesce(e.before::text, '') || ' ' || coalesce(e.after::text, '') "
                   "FROM public.activity_events e JOIN directory.users u ON u.id = e.actor_id "
                   f"WHERE e.workspace_id = {wd._q(ws.id)}::uuid AND u.email = {wd._q(ws.email('admin'))}")
    assert any(old in r[0] and new in r[0] for r in rows), rows


def test_migrations_apply_to_an_empty_database():
    """Every migration applies to a database built from the migrations alone (migrations runbook)."""
    wd.deploy_trusted(cg.repo(), database=wd.empty_database())
