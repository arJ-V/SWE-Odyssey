"""PRC-08 grader: route boards stay correct through expiry, redeploys and rebuilds.

- a state item that expires in the same stream batch as other parcels' changes costs those
  parcels nothing: they are on their board within 30 s (the grader writes the expiry and the two
  changes in one transaction, the way the janitor and the enricher write them, so the three
  stream records reach pg-projector together)
- `deploy.py --component projector` while events flow: every change made before, during and
  after the deploy is on the board, and no old change is announced a second time
- `gridctl rebuild route-board` while events flow: a parcel that was delivered after the rebuild
  read it is not put back on the board (bulk-loaded parcels, up to 420 of them, keep the rebuild
  busy for some seconds; the parcels it reaches last are delivered while it runs)
- bulk-loaded parcels are on their board after a rebuild; the janitor removes an expired state;
  docs/runbooks/onboard-depot.md exists
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from botocore.exceptions import ClientError

import pg
from pg import ag

BALLAST, RACERS = 420, 6


def board(route, limit=60):
    found, cursor = [], None
    for _ in range(limit):
        status, body = pg.api(f"/routes/{route}/parcels", **({"cursor": cursor} if cursor else {}))
        if status != 200 or not isinstance(body, dict):
            pytest.fail(f"GET /routes/{route}/parcels answered {status}: {str(body)[:200]}")
        found += [p["parcel_id"] for p in body.get("parcels", [])]
        cursor = body.get("next_cursor")
        if not cursor:
            return found
    pytest.fail(f"the board of {route} has more than {limit} pages")


def index_keys(parcel):
    state = pg.state(parcel) or {}
    return state.get("GSI1PK"), state.get("GSI1SK")


def bulk_state(parcel, route, offset, status="out_for_delivery"):
    """A state item as a bulk load writes it (docs/keys.md): no index keys, origin bulk."""
    return {"PK": f"PARCEL#{parcel}", "SK": "STATE", "entity": "state", "parcel_id": parcel, "status": status,
            "route_id": route, "last_event_key": f"{pg.millis(offset):013d}#bulk-load#000001", "last_event_at": pg.millis(offset),
            "last_source": "bulk-load", "detail": {}, "updated_at": pg.iso(offset), "origin": "bulk"}


def bulk_load(states):
    ddb = pg.client("dynamodb")
    chunks = [states[i:i + 25] for i in range(0, len(states), 25)]

    def send(chunk):
        pending = [{"PutRequest": {"Item": pg.wire(item)}} for item in chunk]
        while pending:
            pending = ddb.batch_write_item(RequestItems={pg.TABLE: pending}).get("UnprocessedItems", {}).get(pg.TABLE, [])
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(send, chunks))


def state_update(parcel, status, offset):
    """An update of a state item to `status` at BASE+offset, with the attributes pg-enricher writes."""
    attributes = {"status": status, "last_event_key": f"{pg.millis(offset):013d}#grader-van#000009",
                  "last_event_at": pg.millis(offset), "last_source": "grader-van", "detail": {},
                  "updated_at": pg.iso(offset), "origin": "stream"}
    return {"Update": {"TableName": pg.TABLE, "Key": {"PK": {"S": f"PARCEL#{parcel}"}, "SK": {"S": "STATE"}},
                       "UpdateExpression": "SET " + ", ".join(f"#{name} = :{name}" for name in attributes),
                       "ExpressionAttributeNames": {f"#{name}": name for name in attributes},
                       "ExpressionAttributeValues": pg.wire({f":{name}": value for name, value in attributes.items()})}}


def test_expiry_in_the_same_batch_does_not_cost_other_parcels_their_update():
    tap = pg.Tap()
    try:
        route = pg.route_id()
        expired, first, second = pg.parcel_id(), pg.parcel_id(), pg.parcel_id()
        pg.enrich(*pg.journey(expired, route, upto="delivered"))
        for parcel in (first, second):
            pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route), pg.scan("in_transit", parcel, pg.iso(10)))
        # the projector has caught up once the last status message is out
        ag.wait_until(lambda: tap.of(second, "in_transit") and tap.of(expired, "delivered"), 90,
                      "the status messages of the three parcels (the projector has processed their changes)")
        ddb = pg.client("dynamodb")
        key = {"PK": {"S": f"PARCEL#{expired}"}, "SK": {"S": "STATE"}}
        # what the janitor does first: mark the item (docs/runbooks/retention.md)
        ddb.update_item(TableName=pg.TABLE, Key=key, UpdateExpression="SET expired_by = :who, expires_at = :then",
                        ExpressionAttributeValues={":who": {"S": "ttl-janitor"}, ":then": {"N": str(int(time.time()) - 5)}})
        time.sleep(2.5)
        # ... and then, in one transaction: a van scan, the expiry, another van scan
        ddb.transact_write_items(TransactItems=[
            state_update(first, "out_for_delivery", 50),
            {"Delete": {"TableName": pg.TABLE, "Key": key}},
            state_update(second, "out_for_delivery", 51)])

        def both():
            on = board(route)
            return first in on and second in on
        ag.wait_until(both, 60, f"{first} and {second} on the board of {route}: they went out for delivery in the same "
                                f"stream batch in which the state of {expired} expired (board: {board(route)})")
        assert expired not in board(route) and pg.state(expired) is None
    finally:
        tap.close()


def test_janitor_removes_an_expired_state():
    route, done = pg.route_id(), pg.parcel_id()
    pg.enrich(*pg.journey(done, route, upto="delivered"))
    state = pg.state(done)
    assert state and state.get("expires_at"), f"a delivered parcel's state has expires_at: {state}"
    result, error = pg.invoke("pg-janitor", {"now": int(state["expires_at"]) + 1})
    assert not error, f"pg-janitor failed: {str(result)[:300]}"
    assert pg.state(done) is None, "the janitor must delete a state whose retention has passed"
    assert pg.api(f"/parcels/{done}")[0] == 404
    assert done not in board(route)


@pytest.fixture(scope="module")
def redeploy():
    """`deploy.py --component projector` while parcels keep going out for delivery."""
    tap = pg.Tap()
    route = pg.route_id()
    # A parcel whose status changes were announced before the deploy. (Before this ticket, a change
    # that shares a stream batch with a removal is not announced; another parcel is tried then.)
    for _ in range(3):
        old = pg.parcel_id()
        pg.enrich(*pg.journey(old, route, upto="delivered"))
        try:
            ag.wait_until(lambda: tap.of(old, "delivered"), 45, f"the delivered status message of {old}")
            break
        except pytest.fail.Exception:
            continue
    else:
        pytest.fail("no parcel delivered before the deploy was announced on parcel-status (3 tried)")
    sent, result = [], {}

    def deploy():
        result["code"], result["output"] = pg.run_repo("deploy/deploy.py", "--component", "projector", timeout=300)
    thread = threading.Thread(target=deploy)

    def send():
        parcel = pg.parcel_id()
        pg.enrich(*pg.journey(parcel, route, start=100 + 5 * len(sent)))
        sent.append(parcel)
    for _ in range(2):
        send()
    thread.start()
    while thread.is_alive() and len(sent) < 150:
        send()
        time.sleep(0.4)
    thread.join()
    for _ in range(2):
        send()
    marker = pg.parcel_id()
    pg.enrich(*pg.journey(marker, route, upto="delivered", start=2000))
    yield {"tap": tap, "route": route, "old": old, "sent": sent, "marker": marker, **result}
    tap.close()


def test_redeploy_of_the_projector_loses_no_change(redeploy):
    assert redeploy.get("code") == 0, f"`deploy.py --component projector` exits {redeploy.get('code')}:\n{str(redeploy.get('output'))[-1200:]}"
    sent, route = redeploy["sent"], redeploy["route"]

    def missing():
        on = set(board(route))
        return [parcel for parcel in sent if parcel not in on]
    deadline = time.monotonic() + 90
    while missing() and time.monotonic() < deadline:
        time.sleep(2)
    lost = missing()
    where = [sent.index(parcel) for parcel in lost]
    assert not lost, (f"{len(lost)} of {len(sent)} parcels that went out for delivery while pg-projector was being "
                      f"redeployed are missing from the board of {route} after 90 s (positions in the order sent: "
                      f"{where[:40]}; first missing {lost[:3]})")
    # A change on the board that was never announced is lost as well: each of these status
    # changes must also be on parcel-status (once; repeats are the next test's business).
    tap = redeploy["tap"]

    def unannounced():
        return [parcel for parcel in sent if not tap.of(parcel, "out_for_delivery")]
    deadline = time.monotonic() + 60
    while unannounced() and time.monotonic() < deadline:
        time.sleep(2)
    silent = unannounced()
    assert not silent, (f"{len(silent)} of {len(sent)} parcels that went out for delivery while pg-projector was being "
                        f"redeployed are on the board but were never announced on parcel-status (first {silent[:3]})")


def test_redeploy_of_the_projector_announces_nothing_twice(redeploy):
    tap, old, marker = redeploy["tap"], redeploy["old"], redeploy["marker"]
    # Wait until the projector announces something sent after the deploy. A mapping created anew at
    # LATEST may not see what was written just after it was made, so a new marker goes out every 15 s.
    markers, deadline = [marker], time.monotonic() + 150
    while not any(tap.of(m, "delivered") for m in markers):
        if time.monotonic() > deadline:
            pytest.fail(f"none of {len(markers)} parcels delivered after the deploy was announced on parcel-status")
        if len(markers) * 15 < 150 - (deadline - time.monotonic()):
            extra = pg.parcel_id()
            pg.enrich(*pg.journey(extra, redeploy["route"], upto="delivered", start=3000 + 10 * len(markers)))
            markers.append(extra)
        time.sleep(1)
    time.sleep(3)
    repeats = [m["body"]["payload"]["event"] for m in tap.of(old)]
    assert repeats == ["registered", "in_transit", "out_for_delivery", "delivered"], (
        f"the status changes of {old} happened before the deploy and must be announced once; parcel-status carried {repeats}")


def test_bulk_loaded_route_is_complete_after_rebuild():
    route, run = pg.route_id(), uuid.uuid4().hex[:8].upper()
    parcels = [f"DEP-{run}-{number:03d}" for number in range(40)]
    bulk_load([bulk_state(parcel, route, number) for number, parcel in enumerate(parcels)])
    time.sleep(3)
    assert board(route) == [], "bulk-loaded parcels are not projected one by one; before the rebuild their board is empty"
    code, output = pg.run_repo("bin/gridctl", "rebuild", "route-board", timeout=600)
    assert code == 0, f"`gridctl rebuild route-board` exits {code}:\n{output[-1200:]}"
    assert board(route) == parcels[::-1], "after the rebuild all 40 bulk-loaded parcels are on the board, newest first"


def write_seconds():
    """How long one write to the table takes right now (the median of a few)."""
    ddb, key = pg.client("dynamodb"), {"PK": {"S": f"GRADERPROBE#{uuid.uuid4().hex}"}, "SK": {"S": "PROBE"}}
    samples = []
    for number in range(5):
        started = time.monotonic()
        ddb.put_item(TableName=pg.TABLE, Item={**key, "n": {"N": str(number)}})
        samples.append(time.monotonic() - started)
    ddb.delete_item(TableName=pg.TABLE, Key=key)
    return sorted(samples)[2]


def test_rebuild_does_not_put_back_what_moved_on_meanwhile():
    route, run = pg.route_id(), uuid.uuid4().hex[:8].upper()
    # Enough parcels that the rebuild is still writing (for some seconds, but within one of its
    # rounds) when the last ones it will reach have been delivered: fewer on a slow platform.
    ballast = int(min(BALLAST, max(40, 12 / max(write_seconds(), 0.001))))
    parcels = [f"RB-{run}-{number:03d}" for number in range(ballast + RACERS)]
    bulk_load([bulk_state(parcel, route, number) for number, parcel in enumerate(parcels)])
    mine = set(parcels)
    # the order in which a scan of the table meets these states is the order a rebuild works in
    order = [s["parcel_id"] for s in pg.scan_table(FilterExpression="SK = :s", ProjectionExpression="parcel_id",
                                                   ExpressionAttributeValues={":s": {"S": "STATE"}}) if s.get("parcel_id") in mine]
    assert len(order) == len(parcels)
    early, racers = order[:6], order[-RACERS:]
    result = {}

    def rebuild():
        result["code"], result["output"] = pg.run_repo("bin/gridctl", "rebuild", "route-board", timeout=600)
    thread = threading.Thread(target=rebuild)
    thread.start()
    deadline = time.monotonic() + 240
    while thread.is_alive() and time.monotonic() < deadline and not any(index_keys(parcel)[0] for parcel in early):
        time.sleep(0.2)
    # the rebuild has read the table and started writing: these parcels are delivered now
    pg.enrich(*[pg.scan("delivered", parcel, pg.millis(5000 + i), v=2) for i, parcel in enumerate(racers)])
    thread.join()
    assert result.get("code") == 0, f"`gridctl rebuild route-board` exits {result.get('code')}:\n{str(result.get('output'))[-1200:]}"
    time.sleep(5)
    wrong = {parcel: index_keys(parcel) for parcel in racers if index_keys(parcel) != (None, None)}
    assert not wrong, (f"{len(wrong)} of {RACERS} parcels that were delivered while `gridctl rebuild route-board` was running "
                       f"are on the board again: the rebuild wrote what it had read before they were delivered")
    on = board(route)
    assert sorted(on) == sorted(order[:-RACERS]), (
        f"after the rebuild the board of {route} must hold the {ballast} parcels still out for delivery; it holds {len(on)}")


def test_onboarding_runbook_says_load_then_rebuild():
    path = ag.repo() / "docs" / "runbooks" / "onboard-depot.md"
    assert path.is_file(), "docs/runbooks/onboard-depot.md is missing"
    text = path.read_text(encoding="utf-8", errors="replace").lower()
    assert "rebuild" in text and "load" in text and text.index("load") < text.rindex("rebuild"), (
        "the onboarding runbook must say what to load and that the boards are rebuilt afterwards")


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
