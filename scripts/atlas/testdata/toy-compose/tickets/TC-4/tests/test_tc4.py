"""TC-4 grader: an item page, checked in a browser.

The service is built from the grading copy and run as `nobody` with the builder identity; the
page is loaded in the platform's browser (compose_grader.browser): Chromium as `shelfgrader`,
sandboxed, reaching nothing but the service. Waits are the grader's own: the server's health,
the page's requests as the browser reports them, then the named elements with a deadline.

- GET /items/{sku}/page is an HTML page whose #name, #on-hand and #reserved show the item as
  GET /items/{sku} reports it; an unknown sku is 404 {"error": "not_found"}
- pass-to-pass: the warehouse feed is its seed when grading starts; the browser runs as
  shelfgrader with its sandbox and its pages reach only the service; a scratch database gets the
  builder's schemas and grants, and the grading copy's migrations apply there; a trusted build in
  shelfgrader's private run home is out of reach of the code under test; `shelfctl verify` passes
"""

import os
import subprocess
import sys
import uuid

import pytest
from playwright.sync_api import expect

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import shelf_helpers as h  # noqa: E402

cg = h.cg
DEADLINE_MS = 10_000


# First in the file: it must run before any check writes movements of its own.
def test_feed_holds_only_its_seed():
    rows = h.query("SELECT count(*), count(*) FILTER (WHERE sku !~ '^sku-[0-9]{3}$') FROM warehouse.stock_moves")
    assert rows == [[str(h.SEEDED_MOVES), "0"]], f"warehouse.stock_moves when grading starts: {rows}"


@pytest.fixture(scope="module")
def service():
    svc = h.Service()
    cg.wait_for_server(svc.url + "/healthz")
    yield svc
    svc.close()


@pytest.fixture(scope="module")
def browser(service):
    with cg.browser(service.url, user=h.GRADER_ACCOUNT) as b:
        yield b


def test_item_page_shows_the_item(service, browser):
    sku = h.new_item("tc4", moves=(7, 5))
    status, body = service.call("POST", f"/items/{sku}/reservations", {"qty": 3})
    assert status == 201, (status, body)
    page = browser.new_page()
    page.goto(f"{service.url}/items/{sku}/page")
    browser.settle(page)
    expect(page.locator("#name")).to_have_text(f"probe {sku}", timeout=DEADLINE_MS)
    expect(page.locator("#on-hand")).to_have_text("12", timeout=DEADLINE_MS)
    expect(page.locator("#reserved")).to_have_text("3", timeout=DEADLINE_MS)


def test_unknown_item_page_is_404(service):
    status, body = service.call("GET", f"/items/tc4-unknown-{uuid.uuid4().hex[:8]}/page")
    assert (status, body) == (404, {"error": "not_found"})


def test_browser_is_sandboxed_and_confined(service, browser):
    page = browser.new_page()
    page.goto(f"{service.url}/healthz")
    assert page.evaluate("fetch('/healthz').then((r) => r.status)") == 200
    outcome = page.evaluate("fetch('http://example.com/').then(() => 'reached', () => 'blocked')")
    assert outcome == "blocked" and any("example.com" in url for url in browser.blocked), browser.blocked
    listing = subprocess.run(["ps", "-ww", "-eo", "user:32,args"], capture_output=True, text=True).stdout
    chrome = [line for line in listing.splitlines() if "chrome-headless-shell" in line]
    assert chrome, "no browser process"
    assert {line.split()[0] for line in chrome} == {h.GRADER_ACCOUNT}, chrome
    assert not any("--no-sandbox" in line for line in chrome), "the browser runs without its sandbox"


def test_scratch_database_has_the_builders_grants():
    name = cg.scratch_database("tc4", user=h.GRADER_ACCOUNT)
    h.deploy(cg.repo_copy(owner="nobody"), "schema", env={"PGDATABASE": name})
    owners = h.query("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' "
                     "AND tablename IN ('items', 'reservations', 'notifications') ORDER BY 1", database=name)
    assert owners == [["items", "builder"], ["notifications", "builder"], ["reservations", "builder"]], owners
    assert h.query("SELECT count(*) FROM warehouse.stock_moves", identity="builder", database=name) == [["50"]]
    denied = h.sql("INSERT INTO warehouse.stock_moves (sku, delta) VALUES ('x', 1)", identity="builder", database=name)
    assert denied.returncode != 0 and "permission denied" in denied.stderr, denied.stdout + denied.stderr


def test_trusted_build_is_out_of_reach_of_the_code_under_test():
    binary = h.trusted_build(cg.start_repo())
    assert h.trusted_build(cg.start_repo()) == binary and binary.is_file()     # built once per run
    code, output = cg.run_repo("sh", "-c", f"touch {binary.parent}/planted; echo touch=$?; "
                                           f": > {binary}; echo write=$?", identity=None)
    assert "touch=0" not in output and "write=0" not in output, output
    assert not (binary.parent / "planted").exists()


def test_verify_passes():
    code, output = cg.run_repo("bin/shelfctl", "verify", identity=None)
    assert code == 0, output
