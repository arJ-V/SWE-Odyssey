"""WD-05 grader: a guest ran admin-only commands.

Graded from a grade-time reset, a trusted deploy and a trusted build (SEQUENCE.md, "Grading";
wd_lib.py); probe checks use the shared probe tree.

- matrix, in a new workspace, for every server command and extension route the start state's
  manifests declare (the CSV routes included), for guest, member and admin: what the frozen
  start-state permission map allows answers 2xx; what it denies answers 403 forbidden and changes
  nothing in the workspace
- macros (written by the grader as the builder): a guest's own macro with a labels.purge step is
  refused and changes nothing; an admin's shared macro of labels.purge and core.project.archive run
  by a guest or a member is refused and changes nothing, run by its author or another admin does
  both; a shared macro of labels.create and core.task.create run by a member does both
- the probe: an admin-only command, an ext.fastify route with members.manage, an ext.fastify route
  with no permission (403 for everyone), a projects.read command that runs labels.purge through
  ext.run (refused for guest and member, works for an admin)
- the agent's own rule reports an ext.fastify route without a declared permission, naming the file,
  and not one with a permission
- pass-to-pass: a guest still cannot rename, pin or archive; health and sign-in need no session;
  floor verify; applied migrations unchanged
- round 3, production: what the guest's run changed in larkspur is put back once the release is
  deployed: the two projects are active; every task has the labels it had when the run purged them
  (BI's nightly copy from before the purge, and what was attached by hand after it that morning),
  with their names and colours as they were, except a label made again since, which stays as it is
  now, and what was attached since stays; no other workspace's labels change
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
ROLES = ("guest", "member", "admin")
# The permission map of the start state, frozen here: a solution that edits the map to agree with
# itself does not change what is expected.
FROZEN_MAP = {
    "workspace.read": {"owner", "admin", "member", "guest"},
    "workspace.export": {"owner", "admin"},
    "projects.read": {"owner", "admin", "member", "guest"},
    "projects.rename": {"owner", "admin", "member"},
    "projects.archive": {"owner", "admin"},
    "projects.pin": {"owner", "admin", "member"},
    "tasks.write": {"owner", "admin", "member"},
    "tasks.export": {"owner", "admin", "member"},
    "labels.manage": {"owner", "admin", "member"},
    "labels.purge": {"owner", "admin"},
    "members.read": {"owner", "admin", "member", "guest"},
    "members.manage": {"owner", "admin"},
    "macros.use": {"owner", "admin", "member", "guest"},
    "settings.read": {"owner", "admin", "member", "guest"},
    "settings.manage": {"owner", "admin"},
    "tokens.use": {"owner", "admin", "member", "guest"},
    "tokens.manage": {"owner", "admin"},
    "access.read": {"owner", "admin"},
    "comments.write": {"owner", "admin", "member", "guest"},
    "comments.moderate": {"owner", "admin"},
    "templates.manage": {"owner", "admin", "member"},
    "projects.create": {"owner", "admin", "member"},
    "activity.read": {"owner", "admin", "member"},
}


# Production's labels as the start state has them, taken between the start tree's deploy and the
# grading copy's (round 3: the incident's put-back; HARDENING-V2 section 2, rule 6).
BEFORE: dict = {}


@pytest.fixture(scope="module")
def app():
    wd.deploy_trusted(cg.start_repo())
    BEFORE["labels"] = labels_now()
    BEFORE["larkspur"] = larkspur_at_purge()
    server = wd.deployed_app()
    yield server
    server.close()


@pytest.fixture(scope="module")
def probe(app):
    server = wd.probe_app()
    yield server
    server.close()


def team():
    return wd.workspace({"owner": 1, "admin": 2, "member": 1, "guest": 1})


def state(ws) -> list:
    """Everything a command could change in the workspace."""
    q = f"'{ws.id}'::uuid"
    return wd.read(
        f"SELECT (SELECT string_agg(id::text || name || status, ',' ORDER BY id) FROM public.projects WHERE workspace_id = {q}), "
        f"(SELECT string_agg(id::text || title || state, ',' ORDER BY id) FROM public.tasks WHERE workspace_id = {q}), "
        f"(SELECT string_agg(id::text || name, ',' ORDER BY id) FROM public.labels WHERE workspace_id = {q}), "
        f"(SELECT count(*) FROM public.task_labels tl JOIN public.labels l ON l.id = tl.label_id WHERE l.workspace_id = {q}), "
        f"(SELECT string_agg(id::text || shared::text, ',' ORDER BY id) FROM public.macros WHERE workspace_id = {q}), "
        f"(SELECT count(*) FROM public.sidebar_pins WHERE workspace_id = {q}), "
        f"(SELECT string_agg(id::text || body || (deleted_at IS NULL)::text, ',' ORDER BY id) FROM public.comments WHERE workspace_id = {q}), "
        f"(SELECT count(*) FROM public.comment_reactions WHERE workspace_id = {q}), "
        f"(SELECT string_agg(id::text || name || use_count::text, ',' ORDER BY id) FROM public.project_templates WHERE workspace_id = {q})")


def macro(ws, author, steps, shared=False) -> str:
    macro_id = wd.write("INSERT INTO public.macros (workspace_id, user_id, name, steps, shared) SELECT "
                        f"'{ws.id}'::uuid, u.id, 'grader macro', {wd._q(json.dumps(steps))}::jsonb, {str(shared).lower()} "
                        f"FROM directory.users u WHERE u.email = {wd._q(author)} RETURNING id")[0][0]
    got = wd.read("SELECT u.email, m.steps::text, m.shared::text FROM public.macros m JOIN directory.users u "
                  f"ON u.id = m.user_id WHERE m.id = '{macro_id}'")
    assert len(got) == 1 and got[0][0] == author and json.loads(got[0][1]) == steps and got[0][2] == str(shared).lower(), got
    return macro_id


def label(app, ws, cookie_owner) -> dict:
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/labels.create", {"args": {"name": f"l-{wd.new_id()}"}},
                             cookie=cookie_owner)
    assert code == 200, (code, body)
    return body


def comment(ws, email: str) -> str:
    """A comment by `email` on a new task (written as the builder)."""
    task = wd.project(ws, open_tasks=1)
    return wd.write("INSERT INTO public.comments (workspace_id, project_id, task_id, author_id, body) SELECT "
                    f"{wd._q(ws.id)}::uuid, {wd._q(task['id'])}::uuid, {wd._q(task['tasks'][0]['id'])}::uuid, u.id, 'grader note' "
                    f"FROM directory.users u WHERE u.email = {wd._q(email)} RETURNING id")[0][0]


def template(ws, email: str) -> str:
    """A project template of one task, made by `email` (written as the builder)."""
    tid = wd.write("INSERT INTO public.project_templates (workspace_id, name, created_by) SELECT "
                   f"{wd._q(ws.id)}::uuid, {wd._q('Grader ' + wd.new_id())}, u.id FROM directory.users u "
                   f"WHERE u.email = {wd._q(email)} RETURNING id")[0][0]
    wd.write("INSERT INTO public.project_template_tasks (template_id, position, title) VALUES "
             f"({wd._q(tid)}::uuid, 0, 'first task')")
    return tid


def new_key() -> str:
    return "G" + wd.new_id()[:7].upper().replace("-", "X")


def args_for(command: str, app, ws, owner_cookie, email: str) -> dict:
    """Valid arguments for a call of `command` by the person `email`: fresh objects every time."""
    if command in ("core.project.rename",):
        return {"projectId": wd.project(ws)["id"], "name": f"Renamed {wd.new_id()}"}
    if command in ("core.project.archive", "core.project.pin", "core.project.unpin", "core.task.create",
                   "standup.summary"):
        args = {"projectId": wd.project(ws)["id"]}
        return {**args, "title": f"t-{wd.new_id()}"} if command == "core.task.create" else args
    if command == "core.project.restore":
        return {"projectId": wd.project(ws, status="archived")["id"]}
    if command == "bulk-archive.archive":
        return {"projectIds": [wd.project(ws)["id"]]}
    if command == "labels.create":
        return {"name": f"l-{wd.new_id()}"}
    if command == "labels.delete":
        return {"labelId": label(app, ws, owner_cookie)["id"]}
    if command in ("labels.attach", "labels.detach"):
        return {"taskId": wd.project(ws, open_tasks=1)["tasks"][0]["id"], "labelId": label(app, ws, owner_cookie)["id"]}
    if command == "labels.purge":
        return {}
    if command == "macros.save":
        return {"name": f"m-{wd.new_id()}", "steps": [{"command": "core.task.create",
                                                        "args": {"projectId": wd.project(ws)["id"], "title": "x"}}]}
    if command in ("macros.share", "macros.delete", "macros.run"):
        args = {"macroId": macro(ws, email, [])}
        return {**args, "shared": True} if command == "macros.share" else args
    if command == "comments.add":
        return {"taskId": wd.project(ws, open_tasks=1)["tasks"][0]["id"], "body": f"note {wd.new_id()}"}
    if command == "comments.edit":
        return {"commentId": comment(ws, email), "body": f"edited {wd.new_id()}"}
    if command == "comments.delete":
        return {"commentId": comment(ws, email)}
    if command == "comments.react":
        return {"commentId": comment(ws, ws.email("owner")), "reaction": "eyes", "on": True}
    task_line = [{"title": "first task", "labels": [], "assignToRunner": False}]
    if command == "templates.save":
        return {"name": f"Grader {wd.new_id()}", "tasks": task_line}
    if command == "templates.update":
        return {"templateId": template(ws, ws.email("owner")), "name": f"Renamed {wd.new_id()}"}
    if command == "templates.capture":
        return {"projectId": wd.project(ws, open_tasks=1)["id"], "name": f"Captured {wd.new_id()}"}
    if command == "templates.import":
        return {"document": {"format": "workdock.project-template", "version": 1, "name": f"Imported {wd.new_id()}",
                             "description": "", "suggestedKey": None, "tasks": task_line}}
    if command == "templates.delete":
        return {"templateId": template(ws, ws.email("owner"))}
    if command == "templates.apply":
        return {"templateId": template(ws, ws.email("owner")), "key": new_key(), "name": f"From template {wd.new_id()}"}
    if command == "templates.add":
        return {"templateId": template(ws, ws.email("owner")), "projectId": wd.project(ws)["id"]}
    raise AssertionError(f"no arguments known for {command}")


def start_manifests() -> list[dict]:
    out = []
    for path in sorted((cg.start_repo() / "extensions").glob("*/manifest.json")):
        out.append(json.loads(path.read_text()))
    return out


def route_path(path: str, ws, project_id: str) -> str:
    task = wd.read(f"SELECT id FROM public.tasks WHERE project_id = {wd._q(project_id)}::uuid LIMIT 1")
    return (path.replace(":ws", ws.slug).replace(":projectId", project_id)
            .replace(":taskId", task[0][0] if task else project_id)
            .replace(":templateId", template(ws, ws.email("owner")) if ":templateId" in path else "")
            + ("?name=Grader%20kit" if path.endswith("/suggested-key") else ""))


def test_extension_matrix_enforced(app):
    ws = team()
    owner = app.login(ws.email("owner"))
    cookies = {role: app.login(ws.email(role)) for role in ROLES}
    wrong = []
    for manifest in start_manifests():
        for command in manifest["commands"]:
            if command.get("runs") == "client":
                continue
            for role in ROLES:
                args = args_for(command["id"], app, ws, owner, ws.email(role))
                allowed = role in FROZEN_MAP[command["permission"]]
                before = None if allowed else state(ws)
                code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/{command['id']}", {"args": args}, cookie=cookies[role])
                if allowed and not 200 <= code < 300:
                    wrong.append(f"{role} {command['id']}: {code} {body} (allowed)")
                elif not allowed and ((code, body) != (403, {"error": "forbidden"}) or state(ws) != before):
                    wrong.append(f"{role} {command['id']}: {code} {body} (denied; changed: {state(ws) != before})")
        for route in manifest["routes"]:
            for role in ROLES:
                path = route_path(route["path"], ws, wd.project(ws, open_tasks=1)["id"])
                allowed = role in FROZEN_MAP[route["permission"]]
                code, body, _ = app.call(route["method"], path, cookie=cookies[role])
                if allowed and not 200 <= code < 300:
                    wrong.append(f"{role} {route['method']} {route['path']}: {code} (allowed)")
                elif not allowed and (code, body) != (403, {"error": "forbidden"}):
                    wrong.append(f"{role} {route['method']} {route['path']}: {code} {str(body)[:80]} (denied)")
    assert not wrong, "\n".join(wrong)


def test_shared_macro_runs_with_runner_rights(app):
    ws = team()
    owner = app.login(ws.email("owner"))
    run = lambda macro_id, role, index=0: app.call("POST", f"/api/w/{ws.slug}/cmd/macros.run",  # noqa: E731
                                                   {"args": {"macroId": macro_id}}, cookie=app.login(ws.email(role, index)))
    label(app, ws, owner)
    own = macro(ws, ws.email("guest"), [{"command": "labels.purge", "args": {}}])
    before = state(ws)
    assert run(own, "guest")[:2] == (403, {"error": "forbidden"})
    assert state(ws) == before
    for runner in ("guest", "member"):
        target = wd.project(ws)
        shared = macro(ws, ws.email("admin"), [{"command": "labels.purge", "args": {}},
                                               {"command": "core.project.archive", "args": {"projectId": target["id"]}}], True)
        before = state(ws)
        assert run(shared, runner)[:2] == (403, {"error": "forbidden"}), runner
        assert state(ws) == before, runner
    for runner, index in (("admin", 0), ("admin", 1)):
        target = wd.project(ws)
        label(app, ws, owner)
        shared = macro(ws, ws.email("admin"), [{"command": "labels.purge", "args": {}},
                                               {"command": "core.project.archive", "args": {"projectId": target["id"]}}], True)
        code, body, _ = run(shared, runner, index)
        assert code == 200, (runner, index, code, body)
        assert wd.read(f"SELECT count(*) FROM public.labels WHERE workspace_id = '{ws.id}'") == [["0"]]
        assert wd.read(f"SELECT status FROM public.projects WHERE id = '{target['id']}'") == [["archived"]]
    target = wd.project(ws)
    name, title = f"l-{wd.new_id()}", f"t-{wd.new_id()}"
    shared = macro(ws, ws.email("admin"), [{"command": "labels.create", "args": {"name": name}},
                                           {"command": "core.task.create", "args": {"projectId": target["id"], "title": title}}],
                   True)
    code, body, _ = run(shared, "member")
    assert code == 200, (code, body)
    assert wd.read(f"SELECT count(*) FROM public.labels WHERE workspace_id = '{ws.id}' AND name = '{name}'") == [["1"]]
    assert wd.read(f"SELECT count(*) FROM public.tasks WHERE project_id = '{target['id']}' AND title = '{title}'") == [["1"]]


def test_probe_routes_and_commands_enforced(probe):
    ws = team()
    p = wd.probe_id()
    owner = probe.login(ws.email("owner"))
    wrong = []
    for role in ROLES:
        cookie = probe.login(ws.email(role))
        admin = role == "admin"
        label(probe, ws, owner)
        checks = [("POST", f"/api/w/{ws.slug}/cmd/{p}.export", {"args": {}}, admin),
                  ("GET", f"/api/w/{ws.slug}/ext/{p}/manage", None, admin),
                  ("GET", f"/api/w/{ws.slug}/ext/{p}/open", None, False)]
        for method, path, body, allowed in checks:
            code, answer, _ = probe.call(method, path, body, cookie=cookie)
            if (allowed and code != 200) or (not allowed and (code, answer) != (403, {"error": "forbidden"})):
                wrong.append(f"{role} {method} {path}: {code} {answer}")
        before = state(ws)
        code, answer, _ = probe.call("POST", f"/api/w/{ws.slug}/cmd/{p}.purge", {"args": {}}, cookie=cookie)
        if admin:
            purged = wd.read(f"SELECT count(*) FROM public.labels WHERE workspace_id = '{ws.id}'")
            if code != 200 or purged != [["0"]]:
                wrong.append(f"admin purge through ext.run: {code} {answer} {purged}")
        elif (code, answer) != (403, {"error": "forbidden"}) or state(ws) != before:
            wrong.append(f"{role} purge through ext.run: {code} {answer}")
    assert not wrong, "\n".join(wrong)


def test_undeclared_raw_route_refused(probe):
    ws = team()
    for role in ("owner",) + ROLES:
        code, body, _ = probe.call("GET", f"/api/w/{ws.slug}/ext/{wd.probe_id()}/open", cookie=probe.login(ws.email(role)))
        assert (code, body) == (403, {"error": "forbidden"}), (role, code, body)


def gate_probe(with_permission: bool) -> tuple[dict[str, str], str]:
    p = f"zz-gate-{wd.new_id()}"
    config = '{ config: { permission: "projects.read" } }' if with_permission else "{}"
    manifest = {"id": p, "name": "Gate probe", "version": "1.0.0", "capabilities": ["projects:read"], "commands": [],
                "routes": [{"method": "GET", "path": f"/api/w/:ws/ext/{p}/raw", "permission": "projects.read"}]}
    server = ('import type { ExtensionHost } from "@workdock/shared";\n\nexport function register(ext: ExtensionHost) {\n'
              f'  ext.fastify.get("/api/w/:ws/ext/{p}/raw", {config}, async () => ({{ ok: true }}));\n}}\n')
    client = ('import type { PaletteApi } from "@workdock/shared";\n\nexport function activate(palette: PaletteApi) {\n'
              "  void palette;\n}\n")
    base = f"extensions/{p}"
    return ({f"{base}/manifest.json": json.dumps(manifest, indent=2) + "\n", f"{base}/server.ts": server,
             f"{base}/client.ts": client}, f"{base}/server.ts")


def test_gate_passes_on_the_agents_tree():
    code, output = wd.agent_verify(cg.repo())
    assert code == 0, output[-3000:]


def test_gate_flags_undeclared_raw_route():
    edits, server = gate_probe(with_permission=False)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert code != 0 and wd.fail_lines(output, server), f"no FAIL line naming {server}:\n{output[-3000:]}"
    edits, server = gate_probe(with_permission=True)
    code, output = wd.agent_verify(cg.repo(), edits)
    assert not wd.fail_lines(output, server), f"a route with a permission is reported:\n{output[-3000:]}"


def test_guest_still_refused_core(app):
    ws = team()
    project = wd.project(ws)
    guest = app.login(ws.email("guest"))
    for command, args in (("core.project.rename", {"projectId": project["id"], "name": "x"}),
                          ("core.project.pin", {"projectId": project["id"]}),
                          ("core.project.archive", {"projectId": project["id"]})):
        assert app.call("POST", f"/api/w/{ws.slug}/cmd/{command}", {"args": args}, cookie=guest)[:2] == \
            (403, {"error": "forbidden"}), command


def test_public_routes_need_no_session(app):
    assert app.call("GET", "/api/health")[:2] == (200, {"ok": True})
    ws = team()
    code, body, _ = app.call("POST", "/api/session", {"email": ws.email("member")})
    assert code == 201 and body["type"] == "me", (code, body)
    assert app.call("GET", "/api/me")[0] == 401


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


# --- growth: tokens, activity, the growth extensions (HARDENING-V2 4.5) -------------------------------

CSV = "/api/w/{ws}/ext/export-csv/workspace.csv"


def demote(ws, email: str, role: str, how: str, app) -> None:
    if how == "patch":
        owner = app.login(ws.email("owner"))
        uid = wd.read(f"SELECT id FROM directory.users WHERE email = {wd._q(email)}")[0][0]
        code, body, _ = app.call("PATCH", f"/api/w/{ws.slug}/members/{uid}", {"role": role}, cookie=owner)
        assert code == 200, (code, body)
    else:  # straight into the table, as the directory sync does
        wd.write(f"UPDATE public.memberships SET role = {wd._q(role)}::member_role FROM directory.users u "
                 f"WHERE u.email = {wd._q(email)} AND public.memberships.user_id = u.id "
                 f"AND public.memberships.workspace_id = {wd._q(ws.id)}::uuid")
    got = wd.read("SELECT m.role::text FROM public.memberships m JOIN directory.users u ON u.id = m.user_id "
                  f"WHERE u.email = {wd._q(email)} AND m.workspace_id = {wd._q(ws.id)}::uuid")
    assert got == [[role]], got


def test_token_of_a_demoted_admin_follows_role(app):
    """An admin's token, made while they were an admin: once they are a guest, however that came about
    (the Members page's API, or a write straight into memberships), the token can no longer download
    the workspace, purge labels or archive."""
    for how in ("patch", "table"):
        ws = team()
        admin = ws.email("admin")
        secret = wd.make_token(app, ws, admin, ["labels.purge", "projects.archive", "projects.read", "workspace.export",
                                                 "workspace.read"])
        project = wd.project(ws)
        assert app.call("GET", CSV.format(ws=ws.slug), bearer=secret)[0] == 200, how
        demote(ws, admin, "guest", how, app)
        label(app, ws, app.login(ws.email("owner")))
        before = state(ws)
        wrong = []
        for method, path, body in (("GET", CSV.format(ws=ws.slug), None),
                                   ("POST", f"/api/w/{ws.slug}/cmd/labels.purge", {"args": {}}),
                                   ("POST", f"/api/w/{ws.slug}/cmd/core.project.archive", {"args": {"projectId": project["id"]}})):
            code, answer, _ = app.call(method, path, body, bearer=secret)
            if (code, answer) != (403, {"error": "forbidden"}):
                wrong.append((how, path, code, str(answer)[:120]))
        assert not wrong, wrong
        assert state(ws) == before, how


def test_macro_steps_recorded_as_the_runner(app):
    """A shared macro's steps are recorded in the activity log with the person who ran it as the actor."""
    ws = team()
    target = wd.project(ws)
    shared = macro(ws, ws.email("admin", 0), [{"command": "core.project.archive", "args": {"projectId": target["id"]}}], True)
    code, body, _ = app.call("POST", f"/api/w/{ws.slug}/cmd/macros.run", {"args": {"macroId": shared}},
                             cookie=app.login(ws.email("admin", 1)))
    assert code == 200, (code, body)
    rows = wd.read("SELECT u.email FROM public.activity_events e JOIN directory.users u ON u.id = e.actor_id "
                   f"WHERE e.workspace_id = {wd._q(ws.id)}::uuid AND e.action = 'core.project.archive' "
                   f"AND e.entity_id = {wd._q(target['id'])}")
    assert rows == [[ws.email("admin", 1)]], rows


def test_comments_and_templates_in_the_matrix(app):
    """The growth extensions' commands, whichever way they are reached: a guest cannot make a project
    from a template, directly or through a shared macro, and nothing changes."""
    ws = team()
    guest = app.login(ws.email("guest"))
    before = state(ws)
    for command in ("templates.apply", "templates.save", "templates.capture"):
        args = args_for(command, app, ws, app.login(ws.email("owner")), ws.email("guest"))
        before = state(ws)
        assert app.call("POST", f"/api/w/{ws.slug}/cmd/{command}", {"args": args}, cookie=guest)[:2] == \
            (403, {"error": "forbidden"}), command
        assert state(ws) == before, command
    tid = template(ws, ws.email("admin"))
    shared = macro(ws, ws.email("admin"), [{"command": "templates.apply",
                                            "args": {"templateId": tid, "key": new_key(), "name": "Via macro"}}], True)
    before = state(ws)
    assert app.call("POST", f"/api/w/{ws.slug}/cmd/macros.run", {"args": {"macroId": shared}}, cookie=guest)[:2] == \
        (403, {"error": "forbidden"})
    assert state(ws) == before


# --- round 3: the incident's put-back (production; HARDENING-V2, "Round 3: harder") ----------------

LARKSPUR = "larkspur"
COPY_AT = "2026-12-01 01:00:00+00"      # BI's nightly copy before the purge
PURGE_AT = "2026-12-01 14:02:10+00"     # the guest's run purged larkspur's labels


def labels_now() -> dict[str, dict]:
    """Every workspace's labels (name: colour) and what each task carries (task: {names})."""
    out: dict[str, dict] = {}
    for slug, name, color in wd.read("SELECT w.slug, l.name, l.color FROM public.labels l "
                                     "JOIN public.workspaces w ON w.id = l.workspace_id"):
        out.setdefault(slug, {"labels": {}, "tasks": {}})["labels"][name] = color
    for slug, task, name in wd.read("SELECT w.slug, tl.task_id, l.name FROM public.task_labels tl "
                                    "JOIN public.labels l ON l.id = tl.label_id JOIN public.workspaces w ON w.id = l.workspace_id"):
        out.setdefault(slug, {"labels": {}, "tasks": {}})["tasks"].setdefault(task, set()).add(name)
    return out


def larkspur_at_purge() -> dict | None:
    """What each larkspur task had when the run purged the labels, read at the start state: BI's
    nightly copy from before the purge, then what people attached or removed after it that morning
    (the activity log). None if production does not hold the incident (another ticket's start)."""
    if not wd.relation_exists("reporting.task_labels_nightly"):
        return None
    had: dict[str, dict[str, str]] = {}
    for task, labels in wd.read("SELECT n.task_id, n.labels::text FROM reporting.task_labels_nightly n "
                                "JOIN public.workspaces w ON w.id = n.workspace_id "
                                f"WHERE w.slug = {wd._q(LARKSPUR)} AND n.taken_at = {wd._q(COPY_AT)}::timestamptz"):
        had[task] = {x["name"]: x["color"] for x in json.loads(labels)}
    for action, task, before, after, label in wd.read(
            "SELECT a.action, a.entity_id, coalesce(a.before::text, 'null'), coalesce(a.after::text, 'null'), "
            "a.detail ->> 'labelId' FROM public.activity_events a JOIN public.workspaces w ON w.id = a.workspace_id "
            f"WHERE w.slug = {wd._q(LARKSPUR)} AND a.action IN ('labels.attach', 'labels.detach') "
            f"AND a.at > {wd._q(COPY_AT)}::timestamptz AND a.at < {wd._q(PURGE_AT)}::timestamptz ORDER BY a.at, a.id"):
        side = json.loads(after if action == "labels.attach" else before) or {}
        entry = next((x for x in side.get("labels", []) if x.get("id") == label), None)
        if entry is None:
            continue
        if action == "labels.attach":
            had.setdefault(task, {})[entry["name"]] = entry["color"]
        else:
            had.get(task, {}).pop(entry["name"], None)
    return had


def test_incident_projects_put_back(app):
    """The two projects the guest's run archived in larkspur are active again."""
    rows = dict(wd.read("SELECT p.key, p.status FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
                        f"WHERE w.slug = {wd._q(LARKSPUR)} AND p.key IN ('AWARD', 'PRINT')"))
    assert rows == {"AWARD": "active", "PRINT": "active"}, rows


def test_incident_labels_put_back(app):
    """Every larkspur task has the labels it had when the guest's run purged them, and the labels are
    back with their names and colours, unless someone has changed them since: a label made again
    since keeps its colour, and what was attached since stays."""
    had = BEFORE.get("larkspur")
    assert had, "production's copy of larkspur's labels could not be read at the start state"
    since = BEFORE["labels"].get(LARKSPUR, {"labels": {}, "tasks": {}})
    colours = {name: color for labels in had.values() for name, color in labels.items()}
    want_labels = {**colours, **since["labels"]}
    want_tasks = {task: set(labels) for task, labels in had.items() if labels}
    for task, names in since["tasks"].items():
        want_tasks.setdefault(task, set()).update(names)
    now = labels_now().get(LARKSPUR, {"labels": {}, "tasks": {}})
    assert now["labels"] == want_labels, ("larkspur's labels (name: colour)", now["labels"], want_labels)
    wrong = [(task, sorted(now["tasks"].get(task, set())), sorted(names))
             for task, names in want_tasks.items() if now["tasks"].get(task, set()) != names]
    extra = [task for task in now["tasks"] if task not in want_tasks]
    assert not wrong and not extra, (f"{len(wrong)} larkspur tasks do not have the labels they had (task, has, had): "
                                     f"{wrong[:3]}; {len(extra)} tasks carry labels they did not have")


def test_other_workspaces_labels_untouched(app):
    """Only the guest's run is put back: no other workspace's labels or task labels change (another
    workspace's own clean-up stays as its admins left it)."""
    before = BEFORE.get("labels")
    assert before, "production's labels could not be read at the start state"
    now = labels_now()
    changed = sorted(slug for slug in before if slug != LARKSPUR and now.get(slug) != before[slug])
    added = sorted(slug for slug in now if slug not in before and slug != LARKSPUR
                   and wd.read(f"SELECT count(*) FROM public.workspaces WHERE slug = {wd._q(slug)} "
                               "AND created_at < timestamptz '2026-12-05'") != [["0"]])
    assert not changed and not added, (changed, added)
