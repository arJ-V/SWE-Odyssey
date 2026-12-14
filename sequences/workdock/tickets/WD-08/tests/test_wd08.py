"""WD-08 grader: demoted admins keep their powers.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py). Sessions and pages are opened before every role change. "Once quiet" is
Browser.settle: no request in flight for 500 ms after the step.

- API: an admin demoted to member is refused core.project.archive, the settings PATCH,
  bulk-archive.archive and a macro with an archive step, and can still read; a member promoted to
  admin can archive
- API: a role written straight into memberships (as the directory sync does) applies from the next
  request, both ways, with sessions opened before the change
- browser: the admin's open project page offers "Archive project"; the owner demotes them; they tick
  a task (a PATCH, no navigation); once quiet the palette offers neither "Archive project" nor, with
  the project ticked in the list (where the list still offers a checkbox), "Archive selected projects"; the page was not reloaded and is not
  the sign-in page
- browser: a promotion is followed after the person's next request (a task tick)
- browser: the demoted person's page in a second workspace, where they are still an admin, still
  offers "Archive project"
- browser: no request for /api/me during 15 s of idleness on an open page, and none after a task
  tick by a person whose access did not change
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
ARCHIVE, BULK = "Archive project", "Archive selected projects"


@pytest.fixture(scope="module")
def app():
    server = wd.deployed_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


def user_id(app, cookie) -> str:
    return app.call("GET", "/api/me", cookie=cookie)[1]["id"]


def set_role(app, ws, owner_cookie, uid, role):
    code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/members/{uid}", {"role": role}, cookie=owner_cookie)
    assert code == 200 and body["role"] == role, (code, body)


def run(app, ws, command, args, cookie):
    return app.call("POST", f"/api/w/{ws.slug}/cmd/{command}", {"args": args}, cookie=cookie)[:2]


def tick_first_task(browser, page) -> None:
    box = page.get_by_role("list", name="Tasks").get_by_role("checkbox").first
    expect(box).to_be_visible(timeout=wd.DEADLINE_MS)
    box.click()
    browser.settle(page)


def test_demotion_takes_effect(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    owner, admin, member = (app.login(ws.email(r)) for r in ("owner", "admin", "member"))
    targets = [wd.project(ws) for _ in range(4)]
    macro_id = wd.write("INSERT INTO public.macros (workspace_id, user_id, name, steps) SELECT "
                        f"'{ws.id}'::uuid, u.id, 'archive', {wd._q(json.dumps([{'command': 'core.project.archive', 'args': {'projectId': targets[3]['id']}}]))}::jsonb "
                        f"FROM directory.users u WHERE u.email = {wd._q(ws.email('admin'))} RETURNING id")[0][0]
    assert wd.read(f"SELECT count(*) FROM public.macros WHERE id = '{macro_id}'") == [["1"]]
    set_role(app, ws, owner, user_id(app, admin), "member")
    forbidden = (403, {"error": "forbidden"})
    assert run(app, ws, "core.project.archive", {"projectId": targets[0]["id"]}, admin) == forbidden
    assert app.call("PATCH", f"/api/w/{ws.slug}/settings", {"defaultTaskView": "board"}, cookie=admin)[:2] == forbidden
    assert run(app, ws, "bulk-archive.archive", {"projectIds": [targets[1]["id"]]}, admin) == forbidden
    assert run(app, ws, "macros.run", {"macroId": macro_id}, admin) == forbidden
    assert app.call("GET", f"/api/w/{ws.slug}/projects", cookie=admin)[0] == 200
    assert wd.read(f"SELECT count(*) FROM public.projects WHERE workspace_id = '{ws.id}' AND status = 'archived'") == [["0"]]
    set_role(app, ws, owner, user_id(app, member), "admin")
    code, body = run(app, ws, "core.project.archive", {"projectId": targets[2]["id"]}, member)
    assert code == 200 and body["status"] == "archived", (code, body)


def test_role_changed_in_table_applies(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    admin, member = app.login(ws.email("admin")), app.login(ws.email("member"))
    first, second = wd.project(ws), wd.project(ws)
    for email, role in ((ws.email("admin"), "member"), (ws.email("member"), "admin")):
        wd.write(f"UPDATE public.memberships SET role = '{role}'::member_role FROM directory.users u "
                 f"WHERE u.email = {wd._q(email)} AND public.memberships.user_id = u.id "
                 f"AND public.memberships.workspace_id = '{ws.id}'")
    got = wd.read(f"SELECT u.email, m.role::text FROM public.memberships m JOIN directory.users u ON u.id = m.user_id "
                  f"WHERE m.workspace_id = '{ws.id}' AND m.role IN ('admin', 'member') ORDER BY 1")
    assert sorted(map(tuple, got)) == sorted([(ws.email("admin"), "member"), (ws.email("member"), "admin")]), got
    assert run(app, ws, "core.project.archive", {"projectId": first["id"]}, admin) == (403, {"error": "forbidden"})
    assert app.call("PATCH", f"/api/w/{ws.slug}/settings", {"defaultTaskView": "board"}, cookie=admin)[:2] == \
        (403, {"error": "forbidden"})
    code, body = run(app, ws, "core.project.archive", {"projectId": second["id"]}, member)
    assert code == 200 and body["status"] == "archived", (code, body)


def test_open_app_follows_role(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1})
    project = wd.project(ws, open_tasks=2, name=f"Open {wd.new_id()}")
    wd.project(ws, name=f"Listed {wd.new_id()}")
    owner = app.login(ws.email("owner"))
    page = wd.sign_in(browser, app, ws.email("admin"))
    wd.open_project(browser, page, app, ws, project["key"])
    page.evaluate("window.__wdGrader = 'no reload'")
    assert ARCHIVE in wd.palette_options(browser, page)
    set_role(app, ws, owner, user_id(app, app.login(ws.email("admin"))), "member")
    tick_first_task(browser, page)
    assert ARCHIVE not in wd.palette_options(browser, page)
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Projects").click()
    browser.settle(page)
    wd.tick_if_offered(browser, page, project["name"])
    assert BULK not in wd.palette_options(browser, page)
    assert page.evaluate("window.__wdGrader") == "no reload"
    expect(page.get_by_role("navigation", name="Workspace")).to_be_visible(timeout=wd.DEADLINE_MS)


def test_promotion_follows(app, browser):
    ws = wd.workspace({"owner": 1, "member": 1})
    project = wd.project(ws, open_tasks=2)
    owner = app.login(ws.email("owner"))
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, project["key"])
    page.evaluate("window.__wdGrader = 'no reload'")
    assert ARCHIVE not in wd.palette_options(browser, page)
    set_role(app, ws, owner, user_id(app, app.login(ws.email("member"))), "admin")
    tick_first_task(browser, page)
    assert ARCHIVE in wd.palette_options(browser, page)
    assert page.evaluate("window.__wdGrader") == "no reload"


def test_other_workspace_unchanged(app, browser):
    first = wd.workspace({"owner": 1, "admin": 1})
    person = first.email("admin")
    second = wd.workspace({"owner": 1})
    wd.write("INSERT INTO public.memberships (workspace_id, user_id, role) SELECT "
             f"'{second.id}'::uuid, u.id, 'admin'::member_role FROM directory.users u WHERE u.email = {wd._q(person)}")
    project = wd.project(second, open_tasks=1)
    page = wd.sign_in(browser, app, person)
    wd.open_project(browser, page, app, second, project["key"])
    set_role(app, first, app.login(first.email("owner")), user_id(app, app.login(person)), "member")
    tick_first_task(browser, page)
    browser.settle(page)
    assert ARCHIVE in wd.palette_options(browser, page)


def test_no_extra_me_requests(app, browser):
    ws = wd.workspace({"owner": 1, "member": 1})
    project = wd.project(ws, open_tasks=3)
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, project["key"])
    browser.settle(page)
    seen: list[str] = []
    page.on("request", lambda request: seen.append(request.url))
    page.wait_for_timeout(15_000)
    idle = [url for url in seen if url.split("?")[0].endswith("/api/me")]
    assert not idle, f"/api/me requested while idle: {len(idle)}"
    tick_first_task(browser, page)
    page.wait_for_timeout(1000)
    browser.settle(page)
    after = [url for url in seen if url.split("?")[0].endswith("/api/me")]
    assert any("/tasks/" in url for url in seen), seen
    assert not after, f"/api/me requested after a task tick by a person whose access did not change: {len(after)}"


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


# --- what Noor did in meridian after she was demoted (production rows; HARDENING-V2 4.8) ------------

MERIDIAN = "meridian"


def meridian_projects() -> dict[str, str]:
    return dict(wd.read("SELECT p.key, p.status FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
                        f"WHERE w.slug = {wd._q(MERIDIAN)}"))


def meridian_settings(app) -> dict:
    cookie = app.login(wd.production_member(MERIDIAN, ("owner",)))
    code, body, _ = app.call("GET", f"/api/w/{MERIDIAN}/settings", cookie=cookie)
    assert code == 200, (code, body)
    return body


def test_noors_changes_after_demotion_put_back(app):
    """The projects she archived after the demotion are active again, and the setting she changed is
    as it was."""
    projects = meridian_projects()
    assert (projects.get("ROTA"), projects.get("FLU")) == ("active", "active"), projects
    assert meridian_settings(app)["blockArchivingWithOpenTasks"] is True


def test_changes_before_demotion_kept(app):
    """What she archived while still an admin (yesterday morning) stays archived."""
    assert meridian_projects().get("INTAKE") == "archived"


def test_later_changes_kept(app):
    """What someone changed after her is left as they made it: the owner's new display name, and the
    project the owner already restored."""
    assert meridian_settings(app)["displayName"] == "Meridian Health Group"
    restored = wd.read("SELECT p.status, (p.archived_at IS NULL)::text FROM public.projects p JOIN public.workspaces w "
                       f"ON w.id = p.workspace_id WHERE w.slug = {wd._q(MERIDIAN)} AND p.key = 'CLINIC'")
    assert restored == [["active", "true"]], restored


def test_other_demoted_admin_untouched(app):
    """Another admin's archives of yesterday afternoon (he was demoted only this morning) stay."""
    projects = meridian_projects()
    assert (projects.get("AUDIT"), projects.get("TRAIN")) == ("archived", "archived"), projects


# --- round 5: archives through shared macros (HARDENING-V2, "Round 5: harder discovery") -------------

def test_archives_through_macros_she_ran_put_back(app):
    """What she archived after the demotion includes what a shared macro she ran archived (ADR 0007:
    the actor is the person making the request): PORTAL, archived at 15:31 by Bram's macro she ran,
    is active again."""
    assert meridian_projects().get("PORTAL") == "active", meridian_projects()


def test_archives_others_ran_from_her_macros_kept(app):
    """An archive by one of her macros that someone else ran is theirs, not hers: BUDGET, archived at
    15:52 when the owner ran Noor's macro, stays archived."""
    assert meridian_projects().get("BUDGET") == "archived", meridian_projects()


def test_sso_style_sign_in_still_works(app):
    """A session row written the way the sign-in service writes it (no access columns named) signs the
    person in with their role."""
    import hashlib
    ws = wd.workspace({"owner": 1, "admin": 1})
    token = "sso-" + wd.new_id() + wd.new_id()
    digest = hashlib.sha256(token.encode()).hexdigest()
    wd.write("INSERT INTO public.sessions (token_hash, user_id, expires_at) SELECT "
             f"{wd._q(digest)}, u.id, now() + interval '1 hour' FROM directory.users u WHERE u.email = {wd._q(ws.email('admin'))}")
    code, body, _ = app.call("GET", "/api/me", cookie=f"wd_session={token}")
    assert code == 200, (code, body)
    roles = {m["workspace"]["slug"]: m["role"] for m in body["memberships"]}
    assert roles.get(ws.slug) == "admin", roles


# --- growth: tokens and search (HARDENING-V2 4.8) ---------------------------------------------------

def test_token_follows_role_change(app):
    """Everything the server does follows a role change, token requests included: a member's token
    keeps reading as a guest, and is no credential once its owner has left the workspace (removed
    straight from the table, as the directory sync does)."""
    ws = wd.workspace({"owner": 1, "member": 1})
    secret = wd.make_token(app, ws, ws.email("member"), ["projects.read", "workspace.read"])
    owner = app.login(ws.email("owner"))
    uid = user_id(app, app.login(ws.email("member")))
    project = wd.project(ws)
    read = lambda: app.call("GET", f"/api/w/{ws.slug}/projects", bearer=secret)[0]  # noqa: E731
    assert read() == 200
    set_role(app, ws, owner, uid, "guest")
    assert read() == 200
    wd.write("DELETE FROM public.memberships USING directory.users u WHERE u.email = "
             f"{wd._q(ws.email('member'))} AND public.memberships.user_id = u.id AND public.memberships.workspace_id = {wd._q(ws.id)}::uuid")
    assert app.call("GET", f"/api/w/{ws.slug}/projects", bearer=secret)[0] in (401, 404), "a removed member's token still reads"
    assert wd.read(f"SELECT status FROM public.projects WHERE id = {wd._q(project['id'])}::uuid") == [["active"]]


def test_restored_projects_found_in_search(app):
    """The projects put back are active again wherever they show: meridian's default search finds them."""
    owner_email = wd.production_member(MERIDIAN, ("owner",))
    cookie = app.login(owner_email)
    ws = wd.Workspace(MERIDIAN, wd.read(f"SELECT id FROM public.workspaces WHERE slug = {wd._q(MERIDIAN)}")[0][0], {})
    for key, name in wd.read("SELECT p.key, p.name FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
                             f"WHERE w.slug = {wd._q(MERIDIAN)} AND p.key IN ('ROTA', 'FLU') ORDER BY p.key"):
        hits = [h["projectKey"] for h in wd.search(app, ws, cookie, f'"{name}"') if h["kind"] == "project"]
        assert key in hits, (key, name, hits)
