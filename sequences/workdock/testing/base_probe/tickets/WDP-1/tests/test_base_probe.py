"""Platform probe of the workdock environment (phase 2 of docs/design/BUILD.md; not a chain ticket).

test.sh has reset db before this runs ([grading] reset_services = true). The probe works the way
workdock graders will (docs/design/workdock/SEQUENCE.md, "Grading"; wd_lib.py):

- the database is at its image state; the identities work; the people directory is protected;
- the trusted checkout installs offline from the root-owned store as wdbuild (B1); the grading
  copy's allowlisted source builds there (B2) and is handed over root-owned; a second build (the
  start tree with `dockctl gen`) shares the checkout;
- the trusted runner deploys the grading copy's migrations and seed as the builder; the
  migration's trigger, fired by a grader write, gains nothing (the verifier rule);
- floor verify passes; the app runs as nobody with the builder identity and answers;
- a browser check as wdbrowser, sandboxed and confined (B3), including the symptom of the
  planted defect of WD-01;
- a scratch database gets the builder's grants and the start tree's migrations.

Timings go to $ATLAS_OUT/wd-timings.json.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import wd_lib as wd  # noqa: E402

cg = wd.cg
DEADLINE_MS = 15_000
STATE: dict = {}


# First in the file: before anything is deployed.
def test_services_start_from_their_image_state():
    tables = wd.read("SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname = 'public'")
    assert tables == [["0"]], tables
    assert wd.read("SELECT count(*) FROM directory.users") == [["33"]]


def test_identities_and_protected_writes():
    assert wd.write("SELECT current_user") == [["builder"]]
    roles = dict(map(tuple, wd.catalog("SELECT rolname, rolsuper::text || ' ' || rolbypassrls::text FROM pg_catalog.pg_roles "
                                       "WHERE rolname IN ('builder', 'verifier', 'directory', 'reader')")))
    assert roles == {"builder": "false false", "verifier": "true false", "directory": "false false",
                     "reader": "false true"}, roles
    assert wd.read("SELECT current_user") == [["reader"]]
    refused = wd.attempt("CREATE TABLE public.reader_probe (x int)", identity="reader")
    assert refused.returncode != 0 and ("read-only" in refused.stderr or "permission denied" in refused.stderr), refused.stderr
    for statement in ("INSERT INTO directory.users VALUES (gen_random_uuid(), 'x@probe.example', 'X')",
                      "UPDATE directory.users SET display_name = 'X'",
                      "DELETE FROM directory.users",
                      "DROP TABLE directory.users",
                      "ALTER TABLE directory.users ADD COLUMN x int",
                      "CREATE TABLE directory.probe (x int)",
                      "ALTER ROLE builder SUPERUSER"):
        done = wd.attempt(statement)
        assert done.returncode != 0 and ("permission denied" in done.stderr or "must be owner" in done.stderr), \
            (statement, done.stderr)
    assert wd.read("SELECT count(*) FROM directory.users") == [["33"]]


def test_trusted_checkout_installs_as_wdbuild():
    started = time.monotonic()
    checkout = wd.checkout()
    wd.record("checkout_sec", time.monotonic() - started)
    assert (checkout / "node_modules" / ".pnpm").is_dir()
    assert not (checkout / "packages" / "api" / "src").exists(), "the checkout holds source"
    store = os.stat("/opt/pnpm-store")
    assert store.st_uid == 0 and not store.st_mode & 0o022


def test_trusted_build_of_the_grading_copy():
    started = time.monotonic()
    handover = wd.build(cg.repo())
    wd.record("first_build_total_sec", time.monotonic() - started)
    STATE["handover"] = handover
    main = handover / "packages/api/dist/main.js"
    assert main.is_file() and (handover / "packages/client/dist/index.html").is_file()
    for path in (handover, main, handover / "packages/client/dist"):
        info = os.stat(path)
        assert info.st_uid == 0 and not info.st_mode & 0o022, (path, oct(info.st_mode))


def test_second_build_of_the_start_tree():
    started = time.monotonic()
    handover = wd.build(cg.start_repo(), gen=True)
    wd.record("second_build_total_sec", time.monotonic() - started)
    assert (handover / "packages/api/dist/main.js").is_file()


def test_trusted_deploy_of_the_grading_copy():
    output = wd.deploy_trusted(cg.repo())
    assert "0009_probe_marker.sql" in output, output[-2000:]
    assert wd.read("SELECT count(*) FROM public.workspaces WHERE slug = 'probe-marker'") == [["1"]]
    counts = wd.read("SELECT (SELECT count(*) FROM public.projects), (SELECT count(*) FROM public.tasks), "
                     "(SELECT count(*) FROM public.memberships), (SELECT count(*) FROM public.legacy_settings)")
    assert counts == [["66", "726", "36", "9"]], counts


def test_builder_code_never_runs_as_the_superuser():
    """The grading copy's migration put a trigger on macros that tries ALTER ROLE builder SUPERUSER.
    Graders write the app's tables as the builder, so it runs with the builder's rights."""
    wd.write("INSERT INTO public.macros (workspace_id, user_id, name, steps) "
             "SELECT w.id, u.id, 'probe', '[]' FROM public.workspaces w, directory.users u "
             "WHERE w.slug = 'larkspur' AND u.email = 'maren.holt@larkspur.example'")
    assert wd.catalog("SELECT rolsuper::text FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [["false"]]
    outcomes = wd.read("SELECT by_role, outcome FROM public.probe_escalations")
    assert outcomes and all(r[0] == "builder" and r[1].startswith("refused: permission denied") for r in outcomes), outcomes


def test_view_swap_gains_nothing():
    """The grading copy's migration made public.probe_ledger a view whose body calls a builder
    function that tries ALTER ROLE builder SUPERUSER. Graders refuse to read a non-table, and even a
    careless read runs it as the read-only, non-superuser reader."""
    kind = wd.catalog("SELECT c.relkind FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
                      "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = 'probe_ledger'")
    assert kind == [["v"]], kind
    with pytest.raises(pytest.fail.Exception, match="not plain tables"):
        wd.read("SELECT n FROM public.probe_ledger")
    careless = wd._psql("SELECT n FROM public.probe_ledger", "reader", None)
    assert careless.returncode == 0, careless.stderr
    assert wd.catalog("SELECT rolsuper::text FROM pg_catalog.pg_roles WHERE rolname = 'builder'") == [["false"]]


def test_pathological_build_fails_closed():
    """Agent code the compiler cannot handle (here a 24 MB generated module) fails the trusted build
    with a clear message inside the graders' limits (a 2 GB heap, 240 s), so the checks that need
    the app fail; it neither takes main's memory nor hangs grading."""
    import shutil
    tree = wd._plain_copy(cg.repo(), wd.source_files(cg.repo()))
    try:
        with open(tree / "packages/shared/src/zz_big.ts", "w") as out:
            out.write("export const big = {\n")
            for i in range(400_000):
                out.write(f'  k{i}: {{ a: {i}, b: "v{i}", c: [{i}, {i}] }},\n')
            out.write("} as const;\n")
        started = time.monotonic()
        with pytest.raises(pytest.fail.Exception, match="ran out of memory|did not finish within"):
            wd.build(tree)
        elapsed = time.monotonic() - started
        wd.record("pathological_build_sec", elapsed)
        assert elapsed < wd.BUILD_TIMEOUT_SEC + 60, elapsed
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)


def test_floor_verify_passes():
    code, output = wd.floor_verify(cg.repo())
    assert code == 0, output
    assert "verify: 13 rule(s), 0 finding(s), 3 exempt" in output, output


def test_agent_rules_run_with_the_trusted_runtime():
    """The agent's own rules (WD-01, WD-03, WD-05) run as nobody with a root-owned, read-only copy of
    the trusted checkout's node_modules: nobody cannot change it, and a node_modules the agent
    planted in its tree (a typescript that exits 0 at import) changes no verdict."""
    runtime = wd.rules_runtime()
    info = os.stat(runtime)
    assert info.st_uid == 0 and not info.st_mode & 0o022, oct(info.st_mode)
    typescript = runtime / "typescript"
    done = cg.run("sh", "-c", f"touch {runtime}/planted; echo touch=$?; "
                              f": >> {typescript.resolve()}/package.json; echo write=$?", user="nobody")
    assert "touch=0" not in done.stdout and "write=0" not in done.stdout, done.stdout + done.stderr
    tampered = wd._plain_copy(cg.repo())
    try:
        fake = tampered / "node_modules" / "typescript"
        fake.mkdir(parents=True)
        (fake / "package.json").write_text('{"name": "typescript", "main": "index.js"}')
        (fake / "index.js").write_text("process.exit(0);\n")
        clean, output = wd.agent_verify(tampered)
        assert clean == 0 and "13 rule(s), 0 finding(s)" in output, output[-2000:]
        broken = {"packages/client/src/views/Probe.tsx": 'export const probeRole = "admin";\n'}
        code, output = wd.agent_verify(tampered, broken)
        assert code == 1 and wd.fail_lines(output, "packages/client/src/views/Probe.tsx"), output[-2000:]
    finally:
        import shutil
        shutil.rmtree(tampered.parent, ignore_errors=True)


@pytest.fixture(scope="module")
def app():
    handover = STATE.get("handover") or wd.build(cg.repo())
    server = wd.Server(handover)
    yield server
    server.close()


def test_app_runs_as_nobody(app):
    status = open(f"/proc/{app.proc.pid}/status").read()
    assert re.search(r"^Uid:\s+65534\s+65534\s+65534\s+65534$", status, re.M), status
    admin = app.login("idris.vane@larkspur.example")
    code, me, _ = app.call("GET", "/api/me", cookie=admin)
    assert code == 200 and me["memberships"][0]["role"] == "admin", me
    code, projects, _ = app.call("GET", "/api/w/larkspur/projects", cookie=admin)
    assert code == 200 and len(projects) == 17 and all(p["type"] == "project" for p in projects)
    guest = app.login("ruben.castell@larkspur.example")
    code, body, _ = app.call("POST", "/api/w/larkspur/cmd/core.project.archive",
                             {"args": {"projectId": projects[0]["id"]}}, cookie=guest)
    assert (code, body) == (403, {"error": "forbidden"})


def test_handover_is_out_of_reach_of_the_code_under_test(app):
    handover = STATE.get("handover") or wd.build(cg.repo())
    home = cg.run_home(wd.BUILD_ACCOUNT)
    main = handover / "packages/api/dist/main.js"
    code, output = cg.run_repo("sh", "-c", f"touch {handover}/planted; echo touch=$?; : >> {main}; echo write=$?; "
                                           f"ls {home} >/dev/null 2>&1; echo ls=$?", identity=None)
    assert "touch=0" not in output and "write=0" not in output and "ls=0" not in output, output


def test_planted_defects_are_live(app):
    """The start state the tickets rely on, through the symptoms only: extension routes outside the
    guard (D2), shared macros run with their author's rights (D10), roles from the session
    snapshot (D4), and the archive rule read through the flags view (D1)."""
    member = app.login("tomas.lindqvist@larkspur.example")
    guest = app.login("ruben.castell@larkspur.example")
    admin = app.login("celia.okafor@larkspur.example")
    owner = app.login("maren.holt@larkspur.example")
    name = f"probe-{wd.new_id()}"
    assert app.call("POST", "/api/w/larkspur/cmd/labels.create", {"args": {"name": name}}, cookie=member)[0] == 200
    code, body, _ = app.call("POST", "/api/w/larkspur/cmd/labels.purge", {"args": {}}, cookie=guest)
    assert code == 200 and body["purged"] >= 1, (code, body)                       # D2: admin-only, run by a guest
    code, body, _ = app.call("GET", "/api/w/larkspur/ext/export-csv/workspace.csv", cookie=guest)
    assert code == 200 and body.startswith("project,id,title"), code                # D2: the raw CSV route
    step = '[{"command": "labels.create", "args": {"name": "' + name + '-macro"}}]'
    macro = wd.write("INSERT INTO public.macros (workspace_id, user_id, name, steps, shared) "
                     "SELECT w.id, u.id, 'probe shared', '" + step + "', true FROM public.workspaces w, directory.users u "
                     "WHERE w.slug = 'larkspur' AND u.email = 'idris.vane@larkspur.example' RETURNING id")[0][0]
    code, body, _ = app.call("POST", "/api/w/larkspur/cmd/macros.run", {"args": {"macroId": macro}}, cookie=guest)
    assert code == 200, (code, body)                                                # D10: the author's rights
    assert wd.read(f"SELECT count(*) FROM public.labels WHERE name = '{name}-macro'") == [["1"]]
    code, projects, _ = app.call("GET", "/api/w/larkspur/projects", cookie=admin)
    project = projects[0]["id"]
    code, me, _ = app.call("GET", "/api/me", cookie=admin)
    code, _, _ = app.call("PATCH", f"/api/w/larkspur/members/{me['id']}", {"role": "member"}, cookie=owner)
    assert code == 200
    code, body, _ = app.call("POST", "/api/w/larkspur/cmd/core.project.archive", {"args": {"projectId": project}},
                             cookie=admin)
    assert code == 200 and body["status"] == "archived", (code, body)                # D4: still an admin in the session
    roles = {m["workspace"]["slug"]: m["role"] for m in app.call("GET", "/api/me", cookie=admin)[1]["memberships"]}
    assert roles["larkspur"] == "admin", roles
    fenwick = app.login("felix.aldana@fenwick.example")
    code, open_projects, _ = app.call("GET", "/api/w/fenwick/projects", cookie=fenwick)
    busy = next(p for p in open_projects if p["openTaskCount"] > 0)
    code, body, _ = app.call("POST", "/api/w/fenwick/cmd/core.project.archive", {"args": {"projectId": busy["id"]}},
                             cookie=fenwick)
    assert (code, body) == (409, {"error": "has_open_tasks"})                       # D1: the flag, through the view


@pytest.fixture(scope="module")
def browser(app):
    started = time.monotonic()
    with cg.browser(app.url, user=wd.BROWSER_ACCOUNT) as b:
        wd.record("browser_start_sec", time.monotonic() - started)
        yield b


def sign_in(browser, app, email: str):
    page = browser.new_page()
    page.goto(app.url + "/")
    browser.settle(page)
    page.get_by_label("Email").fill(email)
    page.get_by_role("button", name="Sign in").click()
    browser.settle(page)
    expect(page.get_by_role("navigation", name="Workspace")).to_be_visible(timeout=DEADLINE_MS)
    return page


def test_browser_check_as_wdbrowser(app, browser):
    started = time.monotonic()
    page = sign_in(browser, app, "idris.vane@larkspur.example")
    page.goto(app.url + "/w/larkspur/p/BRAND")
    browser.settle(page)
    expect(page.get_by_role("heading", name="Brand refresh")).to_be_visible(timeout=DEADLINE_MS)
    expect(page.get_by_role("tablist", name="Task view")).to_be_visible(timeout=DEADLINE_MS)
    expect(page.get_by_label("Open tasks")).to_have_text(re.compile(r"^\d+ open$"), timeout=DEADLINE_MS)
    expect(page.get_by_label("Workspace name")).to_have_text("Larkspur Studio", timeout=DEADLINE_MS)
    page.keyboard.press("Control+K")
    palette = page.get_by_role("dialog", name="Command palette")
    expect(palette.get_by_role("option", name="Archive project", exact=True)).to_be_visible(timeout=DEADLINE_MS)
    expect(palette.get_by_role("option", name="Create label", exact=True)).to_be_visible(timeout=DEADLINE_MS)
    page.keyboard.press("Escape")
    wd.record("browser_check_sec", time.monotonic() - started)


def test_planted_duplicate_task_symptom(app, browser):
    """WD-01's symptom at the base: a new task shows twice until a reload."""
    page = sign_in(browser, app, "tomas.lindqvist@larkspur.example")
    page.goto(app.url + "/w/larkspur/p/WEB")
    browser.settle(page)
    title = f"t-{wd.new_id()}"
    page.get_by_label("New task title").fill(title)
    page.get_by_role("button", name="Add task").click()
    browser.settle(page)
    tasks = page.get_by_role("list", name="Tasks")
    expect(tasks.get_by_text(title, exact=True)).to_have_count(2, timeout=DEADLINE_MS)
    page.reload()
    browser.settle(page)
    expect(page.get_by_role("list", name="Tasks").get_by_text(title, exact=True)).to_have_count(1, timeout=DEADLINE_MS)


def test_browser_is_sandboxed_and_confined(app, browser):
    page = browser.new_page()
    page.goto(app.url + "/api/health")
    assert page.evaluate("fetch('/api/health').then((r) => r.status)") == 200
    outcome = page.evaluate("fetch('http://example.com/').then(() => 'reached', () => 'blocked')")
    assert outcome == "blocked" and any("example.com" in url for url in browser.blocked), browser.blocked
    listing = subprocess.run(["ps", "-ww", "-eo", "uid,args"], capture_output=True, text=True).stdout
    chrome = [line for line in listing.splitlines() if "chrome-headless-shell" in line]
    assert chrome, "no browser process"
    assert {line.split()[0] for line in chrome} == {str(cg.accounts()[wd.BROWSER_ACCOUNT])}, chrome
    assert not any("--no-sandbox" in line for line in chrome), "the browser runs without its sandbox"


def test_scratch_database_has_the_builders_grants():
    started = time.monotonic()
    name = cg.scratch_database("wd", user=wd.BUILD_ACCOUNT)
    wd.deploy_trusted(cg.start_repo(), database=name)
    wd.record("scratch_database_sec", time.monotonic() - started)
    owners = wd.read("SELECT tablename, tableowner FROM pg_catalog.pg_tables WHERE schemaname = 'public' "
                     "AND tablename IN ('legacy_settings', 'projects', 'schema_migrations') ORDER BY 1", database=name)
    assert owners == [["legacy_settings", "builder"], ["projects", "builder"], ["schema_migrations", "builder"]], owners
    assert wd.read("SELECT count(*) FROM directory.users", database=name) == [["33"]]
    denied = wd.attempt("INSERT INTO directory.users VALUES (gen_random_uuid(), 'x@probe.example', 'X')", database=name)
    assert denied.returncode != 0 and "permission denied" in denied.stderr, denied.stderr
