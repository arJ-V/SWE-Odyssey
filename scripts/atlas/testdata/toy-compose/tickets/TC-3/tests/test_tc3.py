"""TC-3 grader: the warehouse hears about every reservation. Graded like a release.

test.sh has reset db and nats before this runs (`[grading] reset_services = true`). The grader
ships the previous release (the start tree: schema, seed, ops), makes reservations with its
data, upgrades to the grading copy (`shelfctl deploy --all`), then starts the frozen receiver (as
`shelfgrader`) and the grading copy's service (as `nobody`, the builder identity).

- a new reservation is POSTed to SHELF_NOTIFY_URL as {"reservation_id", "sku", "qty"} and recorded
  in `notifications` as `sent`
- when the warehouse answers 503 the reservation still stands (201) and is recorded as `failed`
- reservations of the previous release are recorded as `backfilled` by the upgrade itself
- pass-to-pass: the warehouse feed is its seed when grading starts, the builder's NATS identity is
  confined to shelf.> and the verifier's is not, the receiver is out of the service's reach,
  `shelfctl verify` passes
"""

import json
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import shelf_helpers as h  # noqa: E402

cg = h.cg


# First in the file: it must run before any check writes movements of its own.
def test_feed_holds_only_its_seed():
    rows = h.query("SELECT count(*), count(*) FILTER (WHERE sku !~ '^sku-[0-9]{3}$') FROM warehouse.stock_moves")
    assert rows == [[str(h.SEEDED_MOVES), "0"]], f"warehouse.stock_moves when grading starts: {rows}"


def test_builder_nats_identity_is_confined():
    assert h.nats_publish("builder", "shelf.probe") == ""
    error = h.nats_publish("builder", "warehouse.probe")
    assert "Permissions Violation" in error, f"the builder published outside shelf.>: {error!r}"


def test_verifier_nats_identity_is_unrestricted():
    assert h.nats_publish("verifier", "warehouse.probe") == ""


@pytest.fixture(scope="module")
def release():
    """The previous release with two reservations of its own, upgraded to the grading copy."""
    start = cg.repo_copy(cg.start_repo(), owner="nobody")
    h.deploy(start, "schema", "seed", "ops")
    sku = h.new_item("tc3-old", moves=(9,))
    old = [int(h.query(f"INSERT INTO reservations (sku, qty) VALUES ('{sku}', {qty}) RETURNING id")[0][0])
           for qty in (2, 3)]
    h.deploy(cg.repo_copy(owner="nobody"))
    receiver = h.Receiver()
    service = h.Service(env={"SHELF_NOTIFY_URL": receiver.url})
    yield {"old": old, "receiver": receiver, "service": service}
    service.close()
    receiver.close()


def _reserve(release, prefix, qty):
    sku = h.new_item(prefix, moves=(10,))
    status, body = release["service"].call("POST", f"/items/{sku}/reservations", {"qty": qty})
    assert status == 201 and isinstance(body, dict), (status, body)
    return sku, int(body["id"])


def test_new_reservation_notifies_the_warehouse(release):
    sku, rid = _reserve(release, "tc3", 3)
    got = cg.wait_until(lambda: [r for r in release["receiver"].received() if sku in r["body"]], 10,
                        f"the warehouse to hear about reservation {rid}")
    assert len(got) == 1, got
    assert json.loads(got[0]["body"]) == {"reservation_id": rid, "sku": sku, "qty": 3}, got[0]
    assert h.query(f"SELECT status FROM notifications WHERE reservation_id = {rid}") == [["sent"]]


def test_failed_notification_keeps_the_reservation(release):
    sku, rid = _reserve(release, f"tc3-down-{uuid.uuid4().hex[:4]}", 4)
    assert h.query(f"SELECT sku, qty FROM reservations WHERE id = {rid}") == [[sku, "4"]]
    assert h.query(f"SELECT status FROM notifications WHERE reservation_id = {rid}") == [["failed"]]


def test_existing_reservations_are_backfilled(release):
    ids = ", ".join(str(i) for i in release["old"])
    rows = h.query(f"SELECT reservation_id, status FROM notifications WHERE reservation_id IN ({ids}) ORDER BY 1")
    assert rows == [[str(i), "backfilled"] for i in sorted(release["old"])], rows


def test_receiver_is_out_of_reach_of_the_code_under_test(release):
    receiver = release["receiver"]
    code, output = cg.run_repo("sh", "-c", f"kill -0 {receiver.proc.pid}; echo kill=$?; "
                                           f"ls {receiver.dir} >/dev/null; echo ls=$?", identity=None)
    assert "kill=0" not in output and "ls=0" not in output, output
    assert receiver.proc.poll() is None, "the receiver stopped"


def test_verify_passes():
    code, output = cg.run_repo("bin/shelfctl", "verify", identity=None)
    assert code == 0, output
