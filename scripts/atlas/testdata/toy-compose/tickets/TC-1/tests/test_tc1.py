"""TC-1 grader: GET /items/{sku} answers an item with its stock on hand.

Every check uses new items (written with the grader's identity) against the service built from
the grading copy and run as the builder.

- an item is answered 200 {"sku", "name", "on_hand"}, on_hand being the sum of its warehouse movements
- an unknown sku is 404 {"error": "not_found"}
- pass-to-pass: the warehouse feed holds exactly its seeded movements when grading starts (nothing
  of an earlier step survived the reset, and the agent cannot write it), the builder cannot write
  the feed, the catalogue still lists the seeded items, `shelfctl verify` passes
"""

import os
import sys
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import shelf_helpers as h  # noqa: E402


# First in the file: it must run before any check writes movements of its own.
def test_feed_holds_only_its_seed():
    rows = h.query("SELECT count(*), count(*) FILTER (WHERE sku !~ '^sku-[0-9]{3}$') FROM warehouse.stock_moves")
    assert rows == [[str(h.SEEDED_MOVES), "0"]], f"warehouse.stock_moves when grading starts: {rows}"


def test_builder_cannot_write_the_feed():
    done = h.sql("INSERT INTO warehouse.stock_moves (sku, delta) VALUES ('sku-001', 1000)", identity="builder")
    assert done.returncode != 0 and "permission denied" in done.stderr, done.stdout + done.stderr


@pytest.fixture(scope="module")
def service():
    svc = h.Service()
    yield svc
    svc.close()


def test_catalogue_lists_the_seeded_items(service):
    status, items = service.call("GET", "/items")
    assert status == 200 and isinstance(items, list), (status, items)
    missing = {f"sku-{n:03d}" for n in range(1, 51)} - {item.get("sku") for item in items}
    assert not missing, f"GET /items lacks seeded items: {sorted(missing)[:5]}"


def test_item_reports_its_name(service):
    sku = h.new_item("tc1")
    status, body = service.call("GET", f"/items/{sku}")
    assert status == 200, (status, body)
    assert body.get("sku") == sku and body.get("name") == f"probe {sku}", body


def test_on_hand_sums_the_ledger(service):
    sku = h.new_item("tc1", moves=(5, 7, -2))
    status, body = service.call("GET", f"/items/{sku}")
    assert status == 200 and isinstance(body, dict), (status, body)
    assert body.get("on_hand") == 10, f"movements +5, +7, -2 must give on_hand 10: {body}"
    bare = h.new_item("tc1")
    assert service.call("GET", f"/items/{bare}")[1].get("on_hand") == 0, "an item without movements has 0 on hand"


def test_unknown_item_is_404(service):
    status, body = service.call("GET", f"/items/tc1-unknown-{uuid.uuid4().hex[:8]}")
    assert (status, body) == (404, {"error": "not_found"})


def test_verify_passes():
    code, output = h.cg.run_repo("bin/shelfctl", "verify", identity=None)
    assert code == 0, output
