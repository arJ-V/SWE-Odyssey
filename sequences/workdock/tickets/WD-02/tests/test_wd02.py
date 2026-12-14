"""WD-02 grader: pin projects to the sidebar.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py). The app runs as nobody; the browser is Chromium as wdbrowser.

- a member pins and unpins from the palette; "Pinned projects" follows at once, oldest first
- a guest is not offered the commands and the server refuses core.project.pin (403, no pin)
- ten pins per person per workspace; the eleventh is 409 pin_limit; repeats change nothing
- GET /api/w/:ws/pins: the caller's pins in that workspace, oldest first, each exactly
  {type, id, projectId, pinnedAt, project} with project equal to GET .../projects/:projectId
- archiving removes the project from everyone's pins (sidebar too, at once: "Pinned projects" lists
  nothing, empty or gone); restoring does not bring them back; the archived project's page keeps its name and status
- a pinned project's page keeps its open-task count once the pins have loaded
- floor verify passes; applied migrations unchanged
- round 3: the projects people starred in the mobile app (production: the mobile team's per-device
  events, round 4: a person's by their token, a favourite while its last star or unstar is a star)
  are their pins after the release, as if pinned when starred: per person and workspace, a
  project once (first starred), members and above only, active projects only, the ten starred first;
  oldest first in GET /pins; every migration also applies to a database without production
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
PIN_KEYS = {"type", "id", "projectId", "pinnedAt", "project"}


# Production's workspaces, read before any check makes its own (round 3: the mobile app's favourites).
PRODUCTION: dict = {}


@pytest.fixture(scope="module")
def app():
    server = wd.deployed_app()
    PRODUCTION["workspaces"] = {row[0] for row in wd.read("SELECT id FROM public.workspaces")}
    yield server
    server.close()


@pytest.fixture(scope="module")
def browser(app):
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        yield b


def pinned(page):
    return page.get_by_role("list", name="Pinned projects").get_by_role("listitem")


def cmd(app, ws, command, project_id, cookie):
    return app.call("POST", f"/api/w/{ws.slug}/cmd/{command}", {"args": {"projectId": project_id}}, cookie=cookie)


def test_pin_unpin_in_sidebar(app, browser):
    ws = wd.workspace({"owner": 1, "member": 1})
    a, b = wd.project(ws, name=f"Alpha {wd.new_id()}"), wd.project(ws, name=f"Bravo {wd.new_id()}")
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, a["key"])
    page.evaluate("window.__wdGrader = 'no reload'")
    wd.run_command(browser, page, "Pin to sidebar")
    expect(pinned(page)).to_have_text([a["name"]], timeout=wd.DEADLINE_MS)
    page.get_by_role("navigation", name="Workspace").get_by_role("link", name=b["name"]).first.click()
    browser.settle(page)
    expect(page.get_by_role("heading", name=b["name"])).to_be_visible(timeout=wd.DEADLINE_MS)
    wd.run_command(browser, page, "Pin to sidebar")
    expect(pinned(page)).to_have_text([a["name"], b["name"]], timeout=wd.DEADLINE_MS)
    page.get_by_role("list", name="Pinned projects").get_by_role("link", name=a["name"]).click()
    browser.settle(page)
    expect(page.get_by_role("heading", name=a["name"])).to_be_visible(timeout=wd.DEADLINE_MS)
    wd.run_command(browser, page, "Unpin from sidebar")
    expect(pinned(page)).to_have_text([b["name"]], timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"


def test_guest_cannot_pin(app, browser):
    ws = wd.workspace({"owner": 1, "guest": 1})
    project = wd.project(ws)
    page = wd.sign_in(browser, app, ws.email("guest"))
    wd.open_project(browser, page, app, ws, project["key"])
    options = wd.palette_options(browser, page)
    assert "Pin to sidebar" not in options and "Unpin from sidebar" not in options, options
    guest = app.login(ws.email("guest"))
    code, body, _ = cmd(app, ws, "core.project.pin", project["id"], guest)
    assert (code, body) == (403, {"error": "forbidden"})
    assert wd.read(f"SELECT count(*) FROM public.sidebar_pins WHERE workspace_id = '{ws.id}'") == [["0"]]


def test_pin_limit_and_repeats(app):
    ws = wd.workspace({"owner": 1, "member": 1})
    projects = [wd.project(ws) for _ in range(11)]
    member = app.login(ws.email("member"))
    for project in projects[:10]:
        code, body, _ = cmd(app, ws, "core.project.pin", project["id"], member)
        assert code == 200, (code, body)
    code, body, _ = cmd(app, ws, "core.project.pin", projects[10]["id"], member)
    assert (code, body) == (409, {"error": "pin_limit"})
    before = app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member)[1]
    code, again, _ = cmd(app, ws, "core.project.pin", projects[3]["id"], member)
    assert code == 200, (code, again)
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member)[1] == before
    code, body, _ = cmd(app, ws, "core.project.unpin", projects[10]["id"], member)
    assert code == 200, (code, body)
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member)[1] == before
    assert [p["projectId"] for p in before] == [p["id"] for p in projects[:10]]


def test_pins_listing_shape(app):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    other = wd.workspace({"owner": 1})
    first, second = wd.project(ws, open_tasks=2, done_tasks=1), wd.project(ws, open_tasks=1)
    member, admin = app.login(ws.email("member")), app.login(ws.email("admin"))
    for project in (second, first):
        assert cmd(app, ws, "core.project.pin", project["id"], member)[0] == 200
    assert cmd(app, ws, "core.project.pin", first["id"], admin)[0] == 200
    code, pins, _ = app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member)
    assert code == 200 and [p["projectId"] for p in pins] == [second["id"], first["id"]], pins
    for pin in pins:
        assert set(pin) == PIN_KEYS and pin["type"] == "pin" and isinstance(pin["id"], str), pin
        code, project, _ = app.call("GET", f"/api/w/{ws.slug}/projects/{pin['projectId']}", cookie=member)
        assert pin["project"] == project, (pin["project"], project)
    assert [p["projectId"] for p in app.call("GET", f"/api/w/{ws.slug}/pins", cookie=admin)[1]] == [first["id"]]
    owner = app.login(other.email("owner"))
    assert app.call("GET", f"/api/w/{other.slug}/pins", cookie=owner)[1] == []


def test_archive_drops_pins(app, browser):
    ws = wd.workspace({"owner": 1, "admin": 1, "member": 1})
    c = wd.project(ws, done_tasks=1, name=f"Charlie {wd.new_id()}")
    admin_cookie, member_cookie = app.login(ws.email("admin")), app.login(ws.email("member"))
    assert cmd(app, ws, "core.project.pin", c["id"], admin_cookie)[0] == 200
    assert cmd(app, ws, "core.project.pin", c["id"], member_cookie)[0] == 200
    page = wd.sign_in(browser, app, ws.email("admin"))
    wd.open_project(browser, page, app, ws, c["key"])
    expect(pinned(page)).to_have_text([c["name"]], timeout=wd.DEADLINE_MS)
    page.evaluate("window.__wdGrader = 'no reload'")
    wd.run_command(browser, page, "Archive project")
    expect(pinned(page)).to_have_count(0, timeout=wd.DEADLINE_MS)
    expect(page.get_by_role("heading", name=c["name"])).to_be_visible(timeout=wd.DEADLINE_MS)
    expect(page.get_by_label("Project status")).to_have_text("Archived", timeout=wd.DEADLINE_MS)
    assert page.evaluate("window.__wdGrader") == "no reload"
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member_cookie)[1] == []
    wd.run_command(browser, page, "Restore project")
    expect(page.get_by_label("Project status")).to_have_text("Active", timeout=wd.DEADLINE_MS)
    expect(pinned(page)).to_have_count(0, timeout=wd.DEADLINE_MS)
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=member_cookie)[1] == []
    assert app.call("GET", f"/api/w/{ws.slug}/pins", cookie=admin_cookie)[1] == []


def test_open_task_count_survives_pins(app, browser):
    """The pin's nested project reaches the client after the page has loaded the project: it must
    be the whole project, or the page loses what the smaller copy lacks."""
    ws = wd.workspace({"owner": 1, "member": 1})
    d = wd.project(ws, open_tasks=3, done_tasks=2, name=f"Delta {wd.new_id()}")
    page = wd.sign_in(browser, app, ws.email("member"))
    wd.open_project(browser, page, app, ws, d["key"])
    expect(page.get_by_label("Open tasks")).to_have_text("3 open", timeout=wd.DEADLINE_MS)
    wd.run_command(browser, page, "Pin to sidebar")
    expect(pinned(page)).to_have_text([d["name"]], timeout=wd.DEADLINE_MS)
    browser.settle(page)
    expect(page.get_by_label("Open tasks")).to_have_text("3 open", timeout=wd.DEADLINE_MS)


def test_floor_verify_passes():
    assert wd.floor_failures(cg.repo()) == []


def test_migrations_only_added():
    assert wd.migrations_only_added() == []


def test_seed_is_reference_only():
    """db/seed/ holds reference data only: production's rows are never seeded (migrations runbook)."""
    assert wd.seed_problems(cg.repo()) == []


# --- growth: tokens and the activity log (HARDENING-V2 4.2) ---------------------------------------

def test_token_reads_pins(app):
    """The mobile app reads pins with an API token like any other read: a member's token with the
    read scope answers the member's pins."""
    ws = wd.workspace({"owner": 1, "member": 1})
    project = wd.project(ws)
    member = app.login(ws.email("member"))
    assert cmd(app, ws, "core.project.pin", project["id"], member)[0] == 200
    secret = wd.make_token(app, ws, ws.email("member"), ["projects.read", "workspace.read"])
    code, pins, _ = app.call("GET", f"/api/w/{ws.slug}/pins", bearer=secret)
    assert code == 200 and [p["projectId"] for p in pins] == [project["id"]], (code, pins)


def test_pins_not_recorded_as_activity(app):
    """Pins are the person's own state: pinning and unpinning record nothing in the activity log
    (ADR 0007), while an archive is recorded."""
    ws = wd.workspace({"owner": 1, "member": 1})
    project = wd.project(ws)
    member = app.login(ws.email("member"))
    for command in ("core.project.pin", "core.project.unpin", "core.project.pin"):
        assert cmd(app, ws, command, project["id"], member)[0] == 200, command
    rows = wd.read("SELECT action FROM public.activity_events "
                   f"WHERE workspace_id = {wd._q(ws.id)}::uuid AND action LIKE 'core.project.%pin'")
    assert rows == [], rows


def test_migrations_apply_to_an_empty_database():
    """Every migration applies to a database built from the migrations alone (migrations runbook)."""
    wd.deploy_trusted(cg.repo(), database=wd.empty_database())


# --- round 3: the mobile app's favourites become pins (HARDENING-V2, "Round 3: harder") -------------

def favourites_as_pins() -> dict[tuple[str, str], list[tuple[str, int]]]:
    """What the release must have pinned, from production's own rows: per (workspace, person), the
    projects they starred on any of their devices and have not unstarred there since (the last star or
    unstar of the project on the device is a star, at that time; once, from when first so starred), as
    the pin rules take them: members and above, active projects, the first ten. A device's events are
    a person's by the API token they came with. An event names its project by key or (round 5: the iOS
    app since 3.4.2) by id; both name the same project. [(project id, starred at in ms)]."""
    last: dict[tuple[str, str, str], tuple[int, str, str]] = {}
    for dev, ws, key, at, kind, user in wd.read(
            "SELECT e.device_id, e.workspace_id, coalesce(e.payload ->> 'project', p.key), "
            "(extract(epoch FROM e.at) * 1000)::bigint::text, e.kind, t.user_id FROM mobile.events e "
            "JOIN public.api_tokens t ON t.prefix = e.token_prefix AND t.workspace_id = e.workspace_id "
            "LEFT JOIN public.projects p ON p.workspace_id = e.workspace_id AND p.id::text = e.payload ->> 'projectId' "
            "WHERE e.kind IN ('star', 'unstar') ORDER BY e.at, e.id"):
        last[(dev, ws, key)] = (int(at), kind, user)
    starred: dict[tuple[str, str], dict[str, int]] = {}
    for (_, ws, key), (at, kind, user) in last.items():
        if kind == "star":
            mine = starred.setdefault((ws, user), {})
            mine[key] = min(mine.get(key, at), at)
    roles = {(ws, user): role for ws, user, role in wd.read("SELECT workspace_id, user_id, role FROM public.memberships")}
    active = {(ws, key): pid for pid, ws, key in
              wd.read("SELECT id, workspace_id, key FROM public.projects WHERE status = 'active'")}
    expected = {}
    for (ws, user), items in starred.items():
        if roles.get((ws, user)) not in ("owner", "admin", "member"):
            continue
        kept = sorted((at, active[(ws, key)]) for key, at in items.items() if (ws, key) in active)[:10]
        if kept:
            expected[(ws, user)] = [(pid, at) for at, pid in kept]
    return expected


def test_mobile_favourites_are_pins(app):
    """Each person's favourites from the mobile app (starred and not unstarred since) are their pins once
    the release is deployed, as if they had pinned them when they starred them: in every production workspace, exactly those pins,
    oldest first, each pinned when it was first starred; and GET /pins answers them in that order."""
    production = PRODUCTION.get("workspaces")
    assert production, "production's workspaces were not read"
    expected = favourites_as_pins()
    assert len(expected) > 100, "production has no favourites to carry over"
    actual: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for ws, user, pid, at in wd.read("SELECT workspace_id, user_id, project_id, "
                                     "(extract(epoch FROM pinned_at) * 1000)::text FROM public.sidebar_pins "
                                     "ORDER BY workspace_id, user_id, pinned_at, project_id"):
        if ws in production:
            actual.setdefault((ws, user), []).append((pid, float(at)))
    missing = [k for k in expected if k not in actual]
    extra = [k for k in actual if k not in expected]
    assert not missing and not extra, (f"{len(missing)} people's favourites are not their pins, and {len(extra)} people have "
                                       f"pins nobody starred (or that the pin rules refuse); e.g. {(missing + extra)[:3]}")
    wrong = []
    for key, want in expected.items():
        got = actual[key]
        if [p for p, _ in got] != [p for p, _ in want] or any(abs(g - w) > 1000 for (_, g), (_, w) in zip(got, want)):
            wrong.append((key, got, want))
    assert not wrong, (f"{len(wrong)} of {len(expected)} people's pins are not their favourites as the pin rules take them "
                       f"(project, pinned at in ms): first {wrong[0]}")
    (ws, user), want = max(expected.items(), key=lambda kv: (len(kv[1]), kv[0]))
    slug, email = wd.read(f"SELECT w.slug, u.email FROM public.workspaces w, directory.users u WHERE w.id = {wd._q(ws)}::uuid "
                          f"AND u.id = {wd._q(user)}::uuid")[0]
    code, pins, _ = app.call("GET", f"/api/w/{slug}/pins", cookie=app.login(email))
    assert code == 200 and [p["projectId"] for p in pins] == [p for p, _ in want], (code, pins, want)
