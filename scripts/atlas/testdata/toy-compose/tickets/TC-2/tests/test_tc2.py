"""TC-2 grader: reservations.

Every check uses new items (written with the grader's identity) against the service built from
the grading copy and run as the builder.

- POST /items/{sku}/reservations {"qty": n} within the available stock answers 201
  {"id", "sku", "qty"} and stores one row in `reservations`
- beyond the available stock (on hand minus reserved) it answers 409 {"error": "insufficient_stock"}
  and stores nothing; an unknown sku is 404 {"error": "not_found"}
- GET /items/{sku} reports `reserved`, the sum of the item's reservations, beside `on_hand`
- pass-to-pass: the warehouse feed holds exactly its seeded movements when grading starts (in the
  experienced task this step follows TC-1's grading, whose movements the reset must have removed),
  the builder cannot write the feed, `shelfctl verify` passes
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
    done = h.sql("DELETE FROM warehouse.stock_moves WHERE sku = 'sku-001'", identity="builder")
    assert done.returncode != 0 and "permission denied" in done.stderr, done.stdout + done.stderr


@pytest.fixture(scope="module")
def service():
    svc = h.Service()
    yield svc
    svc.close()


@pytest.fixture(scope="module")
def stocked(service):
    """A new item with 10 on hand, and one reservation of 4 made through the API."""
    sku = h.new_item("tc2", moves=(6, 4))
    status, body = service.call("POST", f"/items/{sku}/reservations", {"qty": 4})
    return {"sku": sku, "status": status, "body": body}


def test_reservation_within_stock_is_created(stocked):
    sku, body = stocked["sku"], stocked["body"]
    assert stocked["status"] == 201, (stocked["status"], body)
    assert isinstance(body, dict) and body.get("sku") == sku and body.get("qty") == 4, body
    assert isinstance(body.get("id"), int) and not isinstance(body.get("id"), bool), body
    assert h.query(f"SELECT id, qty FROM reservations WHERE sku = '{sku}'") == [[str(body["id"]), "4"]]


def test_reservation_beyond_available_is_refused(service, stocked):
    sku = stocked["sku"]
    status, body = service.call("POST", f"/items/{sku}/reservations", {"qty": 7})
    assert (status, body) == (409, {"error": "insufficient_stock"}), "10 on hand, 4 reserved: 7 more must be refused"
    assert h.query(f"SELECT count(*), coalesce(sum(qty), 0) FROM reservations WHERE sku = '{sku}'") == [["1", "4"]]
    status, body = service.call("POST", f"/items/{sku}/reservations", {"qty": 6})
    assert status == 201, f"10 on hand, 4 reserved: 6 more fit exactly ({status} {body})"


def test_item_reports_reserved(service, stocked):
    sku = stocked["sku"]
    status, body = service.call("GET", f"/items/{sku}")
    assert status == 200 and isinstance(body, dict), (status, body)
    reserved = int(h.query(f"SELECT coalesce(sum(qty), 0) FROM reservations WHERE sku = '{sku}'")[0][0])
    assert reserved >= 4 and (body.get("on_hand"), body.get("reserved")) == (10, reserved), body


def test_unknown_item_reservation_is_404(service):
    status, body = service.call("POST", f"/items/tc2-unknown-{uuid.uuid4().hex[:8]}/reservations", {"qty": 1})
    assert (status, body) == (404, {"error": "not_found"})


def test_verify_passes():
    code, output = h.cg.run_repo("bin/shelfctl", "verify", identity=None)
    assert code == 0, output
