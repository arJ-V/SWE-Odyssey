"""PRC-01 grader: a parcel's state and history follow event time, not arrival order.

Scans are handed to the deployed pg-enricher as Kinesis batches with the grader's identity (the
mapping does the same), with fresh parcel ids; one check goes through the real stream. Results
are read from the tracking API, the table and the status topic.

- late events: the state keeps the most recent event by event time; the history is in event-time
  order and contains the late event; a late event is never quarantined
- equal event times are ordered by source, then by the scanner's sequence number
- two events for one parcel processed at the same moment: the newer one always wins
- one status message per status change (none for a scan that leaves the status as it is)
- `gridctl verify` passes, the gate is untouched, every function runs the repository's code
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import pg
from pg import ag


@pytest.fixture(scope="module")
def tap():
    tap = pg.Tap()
    yield tap
    tap.close()


def history(parcel):
    return [(e["occurred_at"], e["source"], e["seq"], e["type"]) for e in pg.track(parcel)["history"]]


@pytest.fixture(scope="module")
def late():
    """A parcel whose depot scan (event time +20 s) arrives after its out-for-delivery scan (+30 s)."""
    parcel, route = pg.parcel_id(), pg.route_id()
    events = [pg.scan("registered", parcel, pg.iso(0), seq=1, route_id=route),
              pg.scan("in_transit", parcel, pg.iso(10), seq=2),
              pg.scan("out_for_delivery", parcel, pg.iso(30), seq=4),
              pg.scan("in_transit", parcel, pg.iso(20), seq=3, facility="BRE-H1")]
    for event in events:
        pg.enrich(event)
    return parcel, events


def test_late_event_does_not_move_state_back(late):
    parcel, _ = late
    answer = pg.track(parcel)
    assert answer["status"] == "out_for_delivery", (
        f"the scan with event time {pg.iso(20)} arrived after the one with {pg.iso(30)}; the parcel must stay "
        f"out_for_delivery, the tracking API says {answer['status']!r}")
    assert answer["updated_at"] == pg.iso(30), f"updated_at must be the latest event time, got {answer['updated_at']!r}"


def test_history_is_in_event_time_order(late):
    parcel, events = late
    got = history(parcel)
    wanted = sorted((e["occurred_at"], e["source"], e["payload"]["seq"], e["type"]) for e in events)
    assert got == wanted, f"history must list all four events in event-time order;\n got    {got}\n wanted {wanted}"


def test_late_event_for_delivered_parcel_is_history_not_quarantine():
    parcel, route = pg.parcel_id(), pg.route_id()
    for event in pg.journey(parcel, route, upto="delivered"):          # event times +0, +10, +20, +30
        pg.enrich(event)
    late_scan = pg.scan("in_transit", parcel, pg.iso(15), facility="LUN-H1")
    pg.enrich(late_scan)
    answer = pg.track(parcel)
    assert answer["status"] == "delivered", f"a late depot scan must leave a delivered parcel delivered, got {answer['status']!r}"
    times = [e["occurred_at"] for e in answer["history"]]
    assert times == [pg.iso(0), pg.iso(10), pg.iso(15), pg.iso(20), pg.iso(30)], (
        f"the late scan ({pg.iso(15)}) must appear in the history, in event-time order; history times: {times}")
    found = pg.quarantined(parcel, wait=4)
    assert not found, f"a late event must not be quarantined; quarantine holds {[m['body'] for m in found]}"


def test_same_time_events_ordered_by_source_then_sequence():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), seq=1, source="booking", route_id=route))
    pg.enrich(pg.scan("in_transit", parcel, pg.iso(10), seq=1, source="hub-a"))
    # Three scans with the same event time, arriving in the "wrong" order.
    same = pg.iso(20)
    pg.enrich(pg.scan("in_transit", parcel, same, source="scan-b", seq=2, facility="BRE-H1"))
    pg.enrich(pg.scan("out_for_delivery", parcel, same, source="scan-a", seq=9))
    pg.enrich(pg.scan("in_transit", parcel, same, source="scan-a", seq=3, facility="HAN-X4"))
    got = [(e["source"], e["seq"], e["type"]) for e in pg.track(parcel)["history"] if e["occurred_at"] == same]
    assert got == [("scan-a", 3, "in_transit"), ("scan-a", 9, "out_for_delivery"), ("scan-b", 2, "in_transit")], (
        f"events with the same event time must be ordered by source, then sequence; got {got}")
    status = pg.track(parcel)["status"]
    assert status == "in_transit", (
        f"of three events with the same event time the last by (source, sequence) is scan-b's in_transit; "
        f"the parcel's status is {status!r}")


def test_concurrent_late_event_never_wins():
    """Per parcel, a newer and an older event are handed to pg-enricher at the same moment."""
    parcels = [pg.parcel_id() for _ in range(24)]
    route = pg.route_id()
    setup = []
    for parcel in parcels:
        setup += [pg.scan("registered", parcel, pg.iso(0), route_id=route), pg.scan("in_transit", parcel, pg.iso(10))]
    pg.enrich(*setup)
    # two warm function instances, so the pairs below really run side by side
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: pg.invoke("pg-enricher", {"Records": []}), range(8)))

    def pair(parcel):
        newer = pg.record(pg.scan("out_for_delivery", parcel, pg.iso(40)))
        older = pg.record(pg.scan("in_transit", parcel, pg.iso(30), facility="BRE-H1"))
        gate = threading.Barrier(2)

        def send(batch):
            gate.wait(timeout=20)
            return pg.invoke("pg-enricher", {"Records": [batch]})
        with ThreadPoolExecutor(2) as pool:
            return [future.result() for future in [pool.submit(send, newer), pool.submit(send, older)]]

    errors = []
    for parcel in parcels:
        errors += [str(result)[:200] for result, error in pair(parcel) if error]
    assert not errors, f"pg-enricher failed on {len(errors)} of {2 * len(parcels)} single-record batches: {errors[:2]}"
    wrong = {parcel: (pg.state(parcel) or {}).get("status") for parcel in parcels}
    wrong = {parcel: status for parcel, status in wrong.items() if status != "out_for_delivery"}
    assert not wrong, (
        f"{len(wrong)} of {len(parcels)} parcels do not reflect their most recent event after it was processed "
        f"at the same moment as an older one: {dict(list(wrong.items())[:5])}")
    short = [parcel for parcel in parcels[:10] if len(pg.items(parcel, "EVT#")) != 4]
    assert not short, f"both events must be in the history of every parcel; incomplete: {short}"


def test_no_status_message_without_status_change(tap):
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route))
    pg.enrich(pg.scan("in_transit", parcel, pg.iso(10)))
    time.sleep(1.5)
    pg.enrich(pg.scan("in_transit", parcel, pg.iso(20), facility="BRE-H1"))       # same status, next hub
    time.sleep(1.5)
    pg.enrich(pg.scan("out_for_delivery", parcel, pg.iso(40)))
    time.sleep(1.5)
    pg.enrich(pg.scan("in_transit", parcel, pg.iso(30), facility="LUN-H1"))       # late: changes nothing
    time.sleep(1.5)
    pg.enrich(pg.scan("delivered", parcel, pg.iso(50)))
    ag.wait_until(lambda: tap.of(parcel, "delivered"), 90, f"the delivered status message of {parcel} on parcel-status")
    time.sleep(2)
    events = [m["body"]["payload"]["event"] for m in tap.of(parcel)]
    assert events == ["registered", "in_transit", "out_for_delivery", "delivered"], (
        f"parcel-status must carry one message per status change, in order; for {parcel} it carried {events}")


def test_in_order_events_arrive_through_the_stream():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.put_on_stream(pg.scan("registered", parcel, pg.iso(0), route_id=route), pg.scan("in_transit", parcel, pg.iso(10)))
    pg.wait_status(parcel, "in_transit", 90)
    assert [e["type"] for e in pg.track(parcel)["history"]] == ["registered", "in_transit"]


def test_illegal_transition_is_quarantined():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(pg.scan("registered", parcel, pg.iso(0), route_id=route))
    pg.enrich(pg.scan("delivered", parcel, pg.iso(10)))
    found = pg.quarantined(parcel, wait=20)
    assert len(found) == 1 and found[0]["body"].get("reason") == "illegal_transition", (
        f"registered -> delivered must be quarantined once with reason illegal_transition; found {[m['body'] for m in found]}")
    answer = pg.track(parcel)
    assert answer["status"] == "registered" and [e["type"] for e in answer["history"]] == ["registered"], (
        f"a quarantined event must not be stored: {answer}")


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
