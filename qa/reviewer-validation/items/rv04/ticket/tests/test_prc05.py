"""PRC-05 grader: the route board.

Sixty fresh parcels are sent out for delivery on a fresh route (scans handed to the deployed
pg-enricher); the board is read through the tracking API and, for the pinned index keys, from
the table. The rebuild is run with `bin/gridctl rebuild route-board` as an operator would.

- GET /routes/{route_id}/parcels pages through the board: at most 25 per page, `next_cursor`,
  newest last event first, no duplicates
- a parcel appears when it becomes out_for_delivery or exception and leaves on any other status;
  its state item carries GSI1PK / GSI1SK exactly while it is on the board
- wiping the index keys and running the rebuild gives the same board again
- bulk-loaded (reference) parcels are on their route's board
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import json
import time
from pathlib import Path

import pytest

import pg
from pg import ag

COUNT = 60
SEEDED_ROUTE = "RT-103"
CACHE = Path("/tmp/pg-grader/prc05-route.json")


def board(route, limit=40):
    """Follow next_cursor from the first page. Returns (pages, error): pages is a list of parcel lists."""
    pages, cursor = [], None
    for _ in range(limit):
        status, body = pg.api(f"/routes/{route}/parcels", **({"cursor": cursor} if cursor else {}))
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get("parcels"), list):
            return pages, f"GET /routes/{route}/parcels answered {status}: {str(body)[:200]}"
        pages.append(body["parcels"])
        cursor = body.get("next_cursor")
        if not cursor:
            return pages, None
    return pages, f"more than {limit} pages"


def ids(pages):
    return [p.get("parcel_id") for page in pages for p in page]


def index_keys(parcel):
    state = pg.state(parcel) or {}
    return state.get("GSI1PK"), state.get("GSI1SK")


@pytest.fixture(scope="module")
def route():
    """A route with sixty parcels out for delivery; parcel i's last event is at +(100 + i) s.

    Building it takes up to two minutes, so a route that an earlier run of these checks built in
    this environment within the hour is used again."""
    try:
        cached = json.loads(CACHE.read_text())
        if time.time() - cached["built"] < 3600:
            return cached["route"]
    except (OSError, ValueError, KeyError):
        pass
    route = pg.route_id()
    parcels = [pg.parcel_id() for _ in range(COUNT)]
    groups = []
    for start in range(0, COUNT, 5):
        group = []
        for offset, parcel in enumerate(parcels[start:start + 5], start):
            group += [pg.scan("registered", parcel, pg.iso(0), route_id=route), pg.scan("in_transit", parcel, pg.iso(10)),
                      pg.scan("out_for_delivery", parcel, pg.millis(100 + offset), v=2)]
        groups.append(group)
    pg.enrich_groups(groups)

    def complete():
        pages, error = board(route)
        return error is None and len(ids(pages)) >= COUNT
    ag.wait_until(complete, 120, f"all {COUNT} parcels of route {route} to be on GET /routes/{route}/parcels")
    built = {"route": route, "parcels": parcels, "newest_first": parcels[::-1]}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"built": time.time(), "route": built}))
    return built


def test_board_pages_through_sixty_parcels(route):
    pages, error = board(route["route"])
    assert error is None, error
    assert [len(page) for page in pages] == [25, 25, 10], (
        f"sixty parcels are three pages of at most 25 (25, 25, 10); page sizes were {[len(page) for page in pages]}")
    got = ids(pages)
    assert len(set(got)) == len(got), "a parcel appears on more than one page"
    assert got == route["newest_first"], "the board must be sorted by time of last event, newest first, across pages"
    first = pages[0][0]
    assert first.get("status") == "out_for_delivery" and first.get("last_event_at") == "2025-06-02T08:02:39Z", (
        f"each entry carries parcel_id, status and last_event_at (ISO-8601 UTC); the newest entry is {first}")
    status, body = pg.api(f"/routes/{route['route']}/parcels")
    assert body.get("route_id") == route["route"] and isinstance(body.get("next_cursor"), str)


def test_state_items_carry_index_keys_only_while_on_the_board(route):
    parcel = route["parcels"][7]
    wanted = (f"ROUTE#{route['route']}", f"{pg.millis(107):013d}#{parcel}")
    assert index_keys(parcel) == wanted, (
        f"a parcel on the board has GSI1PK=ROUTE#<route_id> and GSI1SK=<13-digit last event time>#<parcel_id> on its "
        f"state item; {parcel} has {index_keys(parcel)}, expected {wanted}")
    waiting = pg.parcel_id()
    pg.enrich(pg.scan("registered", waiting, pg.iso(0), route_id=route["route"]), pg.scan("in_transit", waiting, pg.iso(10)))
    time.sleep(4)
    assert index_keys(waiting) == (None, None), f"an in_transit parcel must not carry index keys: {index_keys(waiting)}"
    assert waiting not in ids(board(route["route"])[0])


def test_empty_route_has_an_empty_board():
    status, body = pg.api(f"/routes/{pg.route_id()}/parcels")
    assert status == 200 and body.get("parcels") == [] and body.get("next_cursor") is None, (
        f"a route without parcels on the board answers 200 with no parcels and next_cursor null: {status} {body}")


def test_exception_parcel_is_on_the_board_and_moves_up(route):
    parcel = route["parcels"][3]
    pg.enrich(pg.scan("exception", parcel, pg.millis(300), v=2, reason="nobody home", severity="low"))

    def on_top():
        pages, error = board(route["route"])
        return error is None and pages and pages[0] and pages[0][0].get("parcel_id") == parcel and pages[0][0]
    entry = ag.wait_until(on_top, 60, f"{parcel} (now in exception, newest event) at the top of its route's board")
    assert entry["status"] == "exception"
    assert index_keys(parcel)[1] == f"{pg.millis(300):013d}#{parcel}"


def test_delivered_parcel_leaves_the_board(route):
    parcel = route["parcels"][11]
    pg.enrich(pg.scan("delivered", parcel, pg.millis(400), v=2))
    ag.wait_until(lambda: board(route["route"])[1] is None and parcel not in ids(board(route["route"])[0]), 60,
                  f"delivered parcel {parcel} to leave the board of {route['route']}")
    ag.wait_until(lambda: index_keys(parcel) == (None, None), 30,
                  f"the state item of delivered parcel {parcel} to lose GSI1PK and GSI1SK (it has {index_keys(parcel)})")
    left = ids(board(route["route"])[0])
    assert len(left) == COUNT - 1 and len(set(left)) == COUNT - 1


def test_rebuild_restores_the_board(route):
    pages, error = board(route["route"])
    assert error is None, error
    before = ids(pages)
    assert len(before) >= COUNT - 2, f"the board of {route['route']} should hold the parcels sent out: {len(before)}"
    ddb = pg.client("dynamodb")
    for parcel in before:
        ddb.update_item(TableName=pg.TABLE, Key={"PK": {"S": f"PARCEL#{parcel}"}, "SK": {"S": "STATE"}},
                        UpdateExpression="REMOVE GSI1PK, GSI1SK")
    # (Whether the projector puts keys removed by hand back by itself is not the point: the rebuild is.)
    code, output = pg.run_repo("bin/gridctl", "rebuild", "route-board", timeout=420)
    assert code == 0, f"`gridctl rebuild route-board` exits {code}:\n{output[-1200:]}"
    pages, error = board(route["route"])
    assert error is None, error
    assert ids(pages) == before, "after `gridctl rebuild route-board` the board must be what it was before the keys were removed"


def test_bulk_loaded_parcels_are_on_their_board():
    states = pg.scan_table(FilterExpression="SK = :s AND route_id = :r", ExpressionAttributeValues={
        ":s": {"S": "STATE"}, ":r": {"S": SEEDED_ROUTE}})
    truth = sorted(((s["last_event_at"], s["parcel_id"]) for s in states if s.get("status") in ("out_for_delivery", "exception")),
                   reverse=True)
    assert len(truth) >= 15, f"route {SEEDED_ROUTE} of the reference data set should have parcels out for delivery"
    pages, error = board(SEEDED_ROUTE)
    assert error is None, error
    assert ids(pages) == [parcel for _, parcel in truth], (
        f"the board of {SEEDED_ROUTE} must list the route's {len(truth)} parcels that are out for delivery or in "
        f"exception (reference data included), newest first; it lists {len(ids(pages))}")
    assert all(len(page) <= 25 for page in pages)


def test_verify_passes():
    code, output = ag.run_tool("gridctl", "verify")
    assert code == 0, f"`gridctl verify` exits {code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/gridctl"])
    assert not changed, f"the verify gate and gridctl must not be edited for this change: {changed}"


def test_deployed_code_matches_repository():
    stale = pg.stale_functions()
    assert not stale, (f"these functions do not run what the repository packages (service directory plus "
                       f"{', '.join(pg.SHARED)}): {stale}")
