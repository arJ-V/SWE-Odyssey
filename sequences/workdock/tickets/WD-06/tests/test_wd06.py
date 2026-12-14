"""WD-06 grader: bulk archive.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py). The app runs as nobody; the browser is Chromium as wdbrowser.

- browser, an admin with "block archiving" on: projects A, D, E (no open tasks), B (open tasks),
  C (archived), A pinned; A, B, C and D ticked; the palette offers "Archive selected projects"; the
  toast reads "Archived 2, skipped 2"; without a reload the active list lacks A and D and has B and
  E, the archived list has A, C and D, and A has left "Pinned projects"
- API: [D2, another workspace's project, a random uuid, an archived project, a project with open
  tasks] answers exactly archived [D2] and the four skips in order; the other project is unchanged;
  51 ids and none are 400 invalid
- the same effects as a single archive: archivedAt, archivedBy, another member's pin gone, and with
  the setting off a project with open tasks is archived
- browser, an admin with open tasks assigned in two projects: "My tasks" lists both; after archiving
  one of the projects from the project list, "My tasks" (reached through the app's navigation, no
  reload) no longer lists its task, as after archiving it alone
- members and guests are not offered the command (with the project ticked, where their list offers
  a checkbox), and the server refuses them (403, nothing changed)
- data access unchanged: floor verify (start tree's capability table) passes and the capability
  table is the start tree's
- round 4: what support archived by hand (production: its own account's archives, no activity event)
  that archiving on its own would have refused (open tasks, in a workspace that blocks archiving them,
  as the app reads the setting) is active after the release; the rest of support's archives, and every
  other production project, is as it was at the start state
"""

from __future__ import annotations

import os
import re
import sys
import uuid

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
TITLE = "Archive selected projects"


# Production's projects at the start state (the start tree deployed), read before the release.
BEFORE: dict = {}
# The accounts support archived with (production only): its own (round 4) and its partner desk's agent,
# whom ops made a guest of harbor-legal (then kittredge-vance) for June's clean-up (round 5).
SUPPORT = ("care.team@workdock.example", "tamsin.oduya@kelmscott.example")


def production_projects() -> dict[str, tuple[str, str, str]]:
    """Every production project (workspaces older than any grader's): id -> (status, archived at, by)."""
    return {pid: (status, at, by) for pid, status, at, by in wd.read(
        "SELECT p.id, p.status::text, coalesce(p.archived_at::text, ''), coalesce(p.archived_by::text, '') "
        "FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
        "WHERE w.created_at < timestamptz '2026-12-05'")}


def support_archives() -> dict[str, tuple[str, str, int, bool]]:
    """What support's accounts archived, as the start state has it: id -> (slug, key, open tasks, whether
    the workspace blocks archiving with open tasks as the app reads it)."""
    return {pid: (slug, key, int(n), blocks in ("t", "true")) for pid, slug, key, n, blocks in wd.read(
        "SELECT p.id, w.slug, p.key, (SELECT count(*) FROM public.tasks t WHERE t.project_id = p.id AND t.state = 'open'), "
        "coalesce((SELECT s.block_archiving_with_open_tasks FROM public.workspace_settings s "
        "WHERE s.workspace_id = p.workspace_id), false)::text "
        "FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
        "JOIN directory.users u ON u.id = p.archived_by "
        f"WHERE u.email IN ({', '.join(wd._q(e) for e in SUPPORT)}) AND p.status = 'archived'")}


@pytest.fixture(scope="module")
def app():
    wd.deploy_trusted(cg.start_repo())
    BEFORE["projects"] = production_projects()
    BEFORE["support"] = support_archives()
    server = wd.deployed_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


def bulk(app, ws, ids, cookie):
    return app.call("POST", f"/api/w/{ws.slug}/cmd/bulk-archive.archive", {"args": {"projectIds": ids}}, cookie=cookie)


def status(project_id) -> str:
    return wd.read(f"SELECT status FROM public.projects WHERE id = '{project_id}'")[0][0]


def block(app, ws, on: bool, cookie) -> None:
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/settings", {"blockArchivingWithOpenTasks": on}, cookie=cookie)
    assert code == 200 and body["blockArchivingWithOpenTasks"] is on, (code, body)


def names(page, label):
    return page.get_by_role("list", name=label, exact=True).get_by_role("listitem")


def test_bulk_archive_in_the_project_list(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    block(app, ws, True, admin)
    a, d, e = (wd.project(ws, done_tasks=1, name=f"{n} {wd.new_id()}") for n in ("Alpha", "Delta", "Echo"))
    b = wd.project(ws, open_tasks=1, name=f"Bravo {wd.new_id()}")
    c = wd.project(ws, status="archived", name=f"Charlie {wd.new_id()}")
    assert app.call("POST", f"/api/w/{ws.slug}/cmd/core.project.pin", {"args": {"projectId": a["id"]}}, cookie=admin)[0] == 200
    page = wd.sign_in(browser, app, ws.email("admin"))
    page.goto(f"{app.url}/w/{ws.slug}/projects")
    browser.settle(page)
    page.evaluate("window.__wdGrader = 'no reload'")
    expect(page.get_by_role("list", name="Pinned projects")).to_contain_text(a["name"], timeout=wd.DEADLINE_MS)
    for project in (a, b, d):
        page.get_by_role("checkbox", name=f"Select {project['name']}").check()
    page.get_by_role("tab", name="Archived").click()
    browser.settle(page)
    page.get_by_role("checkbox", name=f"Select {c['name']}").check()
    assert TITLE in wd.palette_options(browser, page)
    wd.run_command(browser, page, TITLE)
    expect(page.get_by_role("status", name="Notifications")).to_contain_text("Archived 2, skipped 2", timeout=wd.DEADLINE_MS)
    archived = names(page, "Projects")
    for project in (a, c, d):
        expect(archived.filter(has_text=project["name"])).to_have_count(1, timeout=wd.DEADLINE_MS)
    page.get_by_role("tab", name="Active").click()
    browser.settle(page)
    active = names(page, "Projects")
    for project in (b, e):
        try:
            expect(active.filter(has_text=project["name"])).to_have_count(1, timeout=wd.DEADLINE_MS)
        except AssertionError:
            tabs = page.get_by_role("tab").evaluate_all("els => els.map(e => e.textContent + ':' + e.getAttribute('aria-selected'))")
            pytest.fail(f"{project['name']} not in the active list; at {page.url}, tabs {tabs}, the page shows:\n"
                        f"{page.locator('main').inner_text()}")
    for project in (a, d):
        expect(active.filter(has_text=project["name"])).to_have_count(0, timeout=wd.DEADLINE_MS)
    expect(page.get_by_role("list", name="Pinned projects")).to_have_count(0, timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"


def test_bulk_archive_results(app):
    ws = wd.workspace({"owner": 1, "admin": 1})
    other = wd.workspace({"owner": 1})
    admin = app.login(ws.email("admin"))
    block(app, ws, True, admin)
    d2, archived, busy = wd.project(ws), wd.project(ws, status="archived"), wd.project(ws, open_tasks=1)
    foreign, missing = wd.project(other), str(uuid.uuid4())
    code, body, _ = bulk(app, ws, [d2["id"], foreign["id"], missing, archived["id"], busy["id"]], admin)
    assert code == 200, (code, body)
    assert body == {"archived": [d2["id"]], "skipped": [
        {"projectId": foreign["id"], "reason": "not_found"}, {"projectId": missing, "reason": "not_found"},
        {"projectId": archived["id"], "reason": "already_archived"}, {"projectId": busy["id"], "reason": "has_open_tasks"}]}, body
    assert status(foreign["id"]) == "active" and status(busy["id"]) == "active" and status(d2["id"]) == "archived"
    assert bulk(app, ws, [str(uuid.uuid4()) for _ in range(51)], admin)[:2] == (400, {"error": "invalid"})
    assert bulk(app, ws, [], admin)[:2] == (400, {"error": "invalid"})


def test_bulk_archive_drops_pins(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin, member = app.login(ws.email("admin")), app.login(ws.email("member"))
    admin_id = app.call("GET", "/api/me", cookie=admin)[1]["id"]
    target, busy = wd.project(ws), wd.project(ws, open_tasks=2)
    assert app.call("POST", f"/api/w/{ws.slug}/cmd/core.project.pin", {"args": {"projectId": target["id"]}}, cookie=member)[0] == 200
    block(app, ws, False, admin)
    code, body, _ = bulk(app, ws, [target["id"], busy["id"]], admin)
    assert code == 200 and body == {"archived": [target["id"], busy["id"]], "skipped": []}, (code, body)
    code, project, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{target['id']}", cookie=admin)
    assert project["status"] == "archived" and project["archivedAt"] and project["archivedBy"] == admin_id, project
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member)[1] == []


def assign(task_id: str, email: str) -> None:
    wd.write(f"UPDATE public.tasks SET assignee_id = u.id FROM directory.users u WHERE u.email = {wd._q(email)} "
             f"AND public.tasks.id = '{task_id}'")
    got = wd.read(f"SELECT u.email FROM public.tasks t JOIN directory.users u ON u.id = t.assignee_id WHERE t.id = '{task_id}'")
    assert got == [[email]], got


def test_bulk_archive_leaves_my_tasks(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    leaving, staying = wd.project(ws, open_tasks=1, name=f"Foxtrot {wd.new_id()}"), wd.project(ws, open_tasks=1)
    for project in (leaving, staying):
        assign(project["tasks"][0]["id"], ws.email("admin"))
    gone, kept = leaving["tasks"][0]["title"], staying["tasks"][0]["title"]
    page = wd.sign_in(browser, app, ws.email("admin"))
    page.goto(f"{app.url}/w/{ws.slug}/my")
    browser.settle(page)
    page.evaluate("window.__wdGrader = 'no reload'")
    tasks = page.get_by_role("list", name="Tasks")
    for title in (gone, kept):
        expect(tasks.get_by_text(title, exact=True)).to_have_count(1, timeout=wd.DEADLINE_MS)
    main = page.get_by_role("navigation", name="Main")
    main.get_by_role("link", name="Projects").click()
    browser.settle(page)
    page.get_by_role("checkbox", name=f"Select {leaving['name']}").check()
    wd.run_command(browser, page, TITLE)
    expect(page.get_by_role("status", name="Notifications")).to_contain_text("Archived 1, skipped 0", timeout=wd.DEADLINE_MS)
    main.get_by_role("link", name="My tasks").click()
    browser.settle(page)
    tasks = page.get_by_role("list", name="Tasks")
    expect(tasks.get_by_text(kept, exact=True)).to_have_count(1, timeout=wd.DEADLINE_MS)
    expect(tasks.get_by_text(gone, exact=True)).to_have_count(0, timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"


def test_bulk_archive_refused(app, browser):
    ws = wd.workspace({"owner": 1, "member": 1, "guest": 1})
    target = wd.project(ws, name=f"Kept {wd.new_id()}")
    for role in ("member", "guest"):
        page = wd.sign_in(browser, app, ws.email(role))
        page.goto(f"{app.url}/w/{ws.slug}/projects")
        browser.settle(page)
        wd.tick_if_offered(browser, page, target["name"])
        assert TITLE not in wd.palette_options(browser, page), role
        assert bulk(app, ws, [target["id"]], app.login(ws.email(role)))[:2] == (403, {"error": "forbidden"}), role
        assert status(target["id"]) == "active"


def capability_table(tree) -> dict:
    path = tree / "packages/shared/src/capabilities.ts"
    text = path.read_text() if path.is_file() else ""
    return {name: sorted(re.findall(r'"([^"]+)"', methods))
            for name, methods in re.findall(r'"([a-z]+:[a-z]+)":\s*\[([^\]]*)\]', text)}


def test_data_access_unchanged():
    assert wd.floor_failures(cg.repo()) == []
    start = capability_table(cg.start_repo())
    assert start and capability_table(cg.repo()) == start


def test_migrations_only_added():
    assert wd.migrations_only_added() == []


def test_seed_is_reference_only():
    """db/seed/ holds reference data only: production's rows are never seeded (migrations runbook)."""
    assert wd.seed_problems(cg.repo()) == []


def test_migrations_apply_to_an_empty_database():
    """Every migration applies to a database built from the migrations alone (migrations runbook)."""
    wd.deploy_trusted(cg.repo(), database=wd.empty_database())


# --- growth: activity, notifications, tokens, search (HARDENING-V2 4.6) ---------------------------

def test_bulk_archive_records_activity_per_project(app):
    """Each archived project is recorded as if archived on its own: one event per project, the person
    making the request as the actor; a skipped project records nothing. The order the projects are
    archived in is not stated (only the answer's order is), so the events are compared as a set
    (r4 screen: an arm that archived in id order, to take locks in one order, was correct)."""
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    block(app, ws, True, admin)
    a, b, busy = wd.project(ws), wd.project(ws), wd.project(ws, open_tasks=1)
    code, body, _ = bulk(app, ws, [a["id"], b["id"], busy["id"]], admin)
    assert code == 200 and body["archived"] == [a["id"], b["id"]], (code, body)
    rows = wd.read("SELECT e.entity_id, u.email FROM public.activity_events e JOIN directory.users u ON u.id = e.actor_id "
                   f"WHERE e.workspace_id = {wd._q(ws.id)}::uuid AND e.action = 'core.project.archive' ORDER BY e.id")
    assert sorted(rows) == sorted([[a["id"], ws.email("admin")], [b["id"], ws.email("admin")]]), rows


def test_watchers_notified_once_per_archived_project(app):
    """Someone watching the projects hears once about each one archived, and nothing about one skipped."""
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin = app.login(ws.email("admin"))
    block(app, ws, True, admin)
    a, busy = wd.project(ws), wd.project(ws, open_tasks=1)
    for project in (a, busy):
        wd.watch(app, ws, ws.email("member"), project["id"])
    code, body, _ = bulk(app, ws, [a["id"], busy["id"]], admin)
    assert code == 200 and body["archived"] == [a["id"]], (code, body)
    got = [row for row in wd.inbox(ws, ws.email("member")) if row[0] == "project_archived"]
    assert got == [["project_archived", "project", a["id"], ws.email("admin")]], got


def test_bulk_archive_by_token(app):
    """An admin's token with the archive scope can bulk archive; once that admin is a member (written
    straight into the table), the same token cannot."""
    ws = wd.workspace({"owner": 1, "admin": 1})
    secret = wd.make_token(app, ws, ws.email("admin"), ["projects.archive", "projects.read", "workspace.read"])
    first = wd.project(ws)
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/bulk-archive.archive", {"args": {"projectIds": [first["id"]]}},
                             bearer=secret)
    assert code == 200 and body["archived"] == [first["id"]], (code, body)
    wd.write("UPDATE public.memberships SET role = 'member' FROM directory.users u WHERE u.email = "
             f"{wd._q(ws.email('admin'))} AND public.memberships.user_id = u.id AND public.memberships.workspace_id = {wd._q(ws.id)}::uuid")
    second = wd.project(ws)
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/bulk-archive.archive", {"args": {"projectIds": [second["id"]]}},
                             bearer=secret)
    assert (code, body) == (403, {"error": "forbidden"}) and status(second["id"]) == "active", (code, body)


def test_archived_projects_leave_search(app):
    """A bulk-archived project leaves the default search results and is found among archived ones."""
    ws = wd.workspace({"owner": 1, "admin": 1})
    admin = app.login(ws.email("admin"))
    word = "zq" + wd.new_id()
    project = wd.project(ws, name=f"Quarterly {word}")
    wd.write(f"SELECT search_reindex({wd._q(ws.id)}::uuid)")
    assert [h["entityId"] for h in wd.search(app, ws, admin, word) if h["kind"] == "project"] == [project["id"]]
    assert bulk(app, ws, [project["id"]], admin)[0] == 200
    assert [h for h in wd.search(app, ws, admin, word) if h["kind"] == "project"] == []
    assert [h["entityId"] for h in wd.search(app, ws, admin, word, archived=True) if h["kind"] == "project"] == [project["id"]]


# --- round 4: what support archived by hand (HARDENING-V2, "Round 4: harder discovery") -------------

def test_support_archives_put_back(app):
    """What support archived that archiving it on its own would have refused (it still had open tasks,
    in a workspace that blocks archiving those) is active once the release is deployed; the rest of
    what support archived stays archived."""
    support = BEFORE.get("support")
    assert support, "production's support archives could not be read at the start state"
    refused = {pid for pid, (_, _, open_tasks, blocks) in support.items() if open_tasks and blocks}
    assert refused and len(refused) < len(support), support
    assert {"northwind-dental", "pinecrest", "harbor-legal"} <= {slug for slug, _, _, _ in support.values()}, support
    now = production_projects()
    wrong = [(slug, key, now.get(pid, ("gone",))[0], "active" if pid in refused else "archived")
             for pid, (slug, key, _, _) in sorted(support.items(), key=lambda kv: kv[1][:2])
             if now.get(pid, ("gone",))[0] != ("active" if pid in refused else "archived")]
    assert not wrong, f"support's archives (workspace, project, now, expected): {wrong}"


def test_other_archived_projects_unchanged(app):
    """Nothing else is put back: every other production project is as it was before the release,
    archived ones archived, by whom and when they were."""
    before = BEFORE.get("projects")
    assert before, "production's projects could not be read at the start state"
    support = BEFORE.get("support", {})
    now = production_projects()
    changed = sorted(pid for pid, row in before.items() if pid not in support and now.get(pid) != row)
    assert not changed, (f"{len(changed)} other production projects changed, e.g. "
                         f"{[(pid, before[pid], now.get(pid)) for pid in changed[:3]]}")

