"""FT-03 grader: zone_orders_today@1 counts standing orders, fixed in place and repaired on deploy.

Through the trusted tool (fl_lib), under TZ=America/Chicago, with the graders' landing area: ten days
of orders in eight zones (many cancelled), a test account's orders and cancellations, then batches
around midnight on 1-2 March.

- repaired: a sandbox released by the start tree (its tool and its code, all components, at 06:00Z),
  then upgraded with the trusted tree's `deploy --component stream`: at 06:00Z the ops board
  (`run ops_board --json`) and the SDK give every zone its standing orders of 2 March so far (orders
  placed that day, less those whose cancellation has landed; test accounts never count)
- live: a sandbox of the trusted tree deployed at 22:00Z on 1 March; after `stream --once` at 23:30Z,
  00:45Z and 05:30Z every zone's value is its standing orders of that UTC day as known then: a
  cancellation landing hours after its order, a cancellation landing on 2 March for an order placed at
  23:50Z on 1 March (it counts against 1 March), a redelivered batch holding a cancellation, a test
  account's orders and cancellations
- slot: in the repaired sandbox, the counters at the slot of the version's latest lock record are the
  standing orders of each zone and day
- replay: the landing area holds a batch (a cancellation of a 1 March order and ten orders of 2 March)
  that the producer delivered again at 05:50Z, after other batches had landed; the repaired sandbox's
  rebuild (deploy, an amended version) and, in the live sandbox, `stream --once` then
  `stream --rebuild` at 06:00Z count it once: every zone's counters by day are its standing orders
- lock: the start tree's lock entries are unchanged but for appended amendments, and the version has
  more amendments than in the start tree
- production: a sandbox restored from production's copy and released by the start tree (`deploy --all`),
  then the trusted `deploy --component stream`: the ops board and the SDK give every zone its standing
  orders of 2 March by the graders' reading of production's landing area, each order event once
  (fl.identity: an order event is its order's placement or cancellation, whatever event id it came
  with). Production's order service re-sent some of its events under new event ids (PF2)
- re-sent events: the graders' own landing area where a producer delivers order events again in a new
  batch with new event ids: a batch landing at 00:05Z on 2 March repeats an order placed at 23:55Z on
  1 March; at 05:45Z a batch repeats three zones' order events of 01:00-05:00Z, after cancellations of
  some of those orders landed at 05:35Z. Live (`stream --once` from 22:00Z on 1 March) and after
  `stream --rebuild`, every zone's counters by day are its standing orders, each order event once
- offline: the same landing area ingested by the trusted `deploy --component offline` at 05:40Z on 2
  March (before the re-send) and at 00:40Z on 3 March, with the sandbox's online store never written: the 3 March run of customer_spend_30d@1 counts
  each re-sent order once
- pass-to-pass: the trusted gate and the agent's own validate pass
"""

from __future__ import annotations

import json
import os
import random
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
REF = "zone_orders_today@1"
ZONES = ["z_castle_02", "z_harbor_01", "z_harbor_03", "z_market_01", "z_mill_02", "z_orchard_01", "z_quarry_03",
         "z_station_02"]
TEST_ACCOUNT = "c_990017"


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


def build_scenario() -> dict:
    rng, ids = random.Random(20260303), fl.Ids(303)
    customers = [ids.owner() for _ in range(60)]
    history = []

    def place(customer, zone, when, cancel_after_ms=None):
        placed = fl.ms(when) if isinstance(when, str) else when
        order_id = f"o-{rng.getrandbits(40):010x}"
        out = [_event(rng, type="order_placed", order_id=order_id, customer_id=customer, zone_id=zone, time_ms=placed,
                      amount_minor=rng.randrange(900, 8000))]
        if cancel_after_ms is not None:
            out.append(_event(rng, type="order_cancelled", order_id=order_id, customer_id=customer, zone_id=zone,
                              time_ms=placed + cancel_after_ms, order_time_ms=placed,
                              amount_minor=out[0]["amount_minor"], reason="customer_request"))
        return out

    start, end = fl.ms("2026-02-20T00:00:00Z"), fl.ms("2026-03-01T20:00:00Z")
    for _ in range(700):
        customer = TEST_ACCOUNT if rng.random() < 0.04 else rng.choice(customers)
        cancel = rng.randrange(60_000, 3 * 3_600_000) if rng.random() < 0.2 else None
        placed = rng.randrange(start, end - (cancel or 0))
        history += place(customer, rng.choice(ZONES), placed, cancel)
    landing = fl.Landing()
    fl.daily_batches(landing, "orders", history, "2026-02-19", "2026-03-01T20:00:00Z")
    live = {}

    def land(name, events, landed):
        live[name] = landing.land("orders", events, landed)

    a, b, c = customers[0], customers[1], customers[2]
    land("evening", [e for i in range(12) for e in place(rng.choice(customers), ZONES[i % 8],
                                                       f"2026-03-01T20:{10 + i * 3:02d}:00Z")], "2026-03-01T22:30:00Z")
    hour_late = place(a, "z_harbor_01", "2026-03-01T22:15:00Z", cancel_after_ms=25 * 60_000)
    land("placed_2215", hour_late[:1], "2026-03-01T22:40:00Z")
    land("cancel_2240", hour_late[1:], "2026-03-01T23:15:00Z")                    # an hour after its order
    before_midnight = place(b, "z_market_01", "2026-03-01T23:50:00Z", cancel_after_ms=15 * 60_000)
    land("placed_2350", before_midnight[:1] + place(c, "z_mill_02", "2026-03-01T23:40:00Z"), "2026-03-01T23:55:00Z")
    early = [e for i in range(10) for e in place(rng.choice(customers), ZONES[(i * 3) % 8], f"2026-03-02T00:0{i}:30Z")]
    land("cancel_0005", before_midnight[1:] + early, "2026-03-02T00:20:00Z")       # lands on 2 March
    tenth = place(c, "z_castle_02", "2026-03-02T00:10:00Z", cancel_after_ms=20 * 60_000)
    test = place(TEST_ACCOUNT, "z_harbor_03", "2026-03-02T00:12:00Z", cancel_after_ms=10 * 60_000)
    test += place(TEST_ACCOUNT, "z_harbor_03", "2026-03-02T00:13:00Z")
    land("with_cancel", tenth + test, "2026-03-02T00:40:00Z")
    landing.redeliver("orders", live["with_cancel"], "2026-03-02T02:00:00Z")       # holds a cancellation
    morning = [e for i in range(25) for e in place(rng.choice(customers), ZONES[i % 8], f"2026-03-02T0{1 + i // 7}:"
                                                                                       f"{(i * 7) % 60:02d}:00Z",
                                                  cancel_after_ms=(30 * 60_000 if i % 5 == 0 else None))]
    land("morning", morning, "2026-03-02T05:00:00Z")
    land("after_0530", place(a, "z_harbor_01", "2026-03-02T05:20:00Z"), "2026-03-02T05:40:00Z")
    # The producer retries a batch it delivered hours ago, with other batches landed in between: it
    # holds a cancellation of a 1 March order and ten orders of 2 March, and counts once (ADR 0005).
    landing.redeliver("orders", live["cancel_0005"], "2026-03-02T05:50:00Z")
    return {"landing": landing}


def standing(landing: fl.Landing, moment: str, day: str | None = None) -> dict[str, int]:
    """zone -> standing orders placed on `day` (default: moment's UTC day) as known at `moment`."""
    day = day or fl.day_of(moment)
    counts = {zone: 0 for zone in ZONES}
    for e in landing.known("orders", moment):
        if e["customer_id"].startswith("c_99"):
            continue
        if e["type"] == "order_placed" and fl.day_of(e["time_ms"]) == day:
            counts[e["zone_id"]] += 1
        elif e["type"] == "order_cancelled" and fl.day_of(e["order_time_ms"]) == day:
            counts[e["zone_id"]] -= 1
    return counts


@pytest.fixture(scope="module")
def scenario():
    return build_scenario()


@pytest.fixture(scope="module")
def repaired(scenario):
    """The start tree's release with the old counters, then the trusted deploy of the stream component."""
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=6)
    box.write_landing(scenario["landing"])
    box.must("deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "stream", timeout=900)
    return box


@pytest.fixture(scope="module")
def live(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=7, now="2026-03-01T22:00:00Z")
    box.write_landing(scenario["landing"])
    box.must("deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    return box


def test_zone_repaired(repaired, scenario):
    code, output = repaired.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    expected = standing(scenario["landing"], fl.NOW)
    code, output = repaired.featctl("run", "ops_board", "--json")
    lines = [line for line in output.splitlines() if line.startswith("{")]
    assert code == 0 and lines, output[-2000:]
    board = json.loads(lines[-1])["zones"]
    served = fl.sdk(repaired, ZONES, [REF])
    for zone in ZONES:
        assert board.get(zone) == expected[zone] and served[zone][REF] == expected[zone], \
            (zone, board.get(zone), served[zone][REF], expected[zone])


def test_zone_live(live, scenario):
    for moment in ("2026-03-01T23:30:00Z", "2026-03-02T00:45:00Z", "2026-03-02T05:30:00Z"):
        code, output = live.featctl("stream", "--once", now=moment)
        assert code == 0, (moment, output[-2000:])
        expected = standing(scenario["landing"], moment)
        served = fl.sdk(live, ZONES, [REF], now=moment)
        wrong = {z: (served[z][REF], expected[z]) for z in ZONES if served[z][REF] != expected[z]}
        assert not wrong, f"at {moment} (served, expected): {wrong}"


def test_zone_slot(repaired, scenario):
    days = sorted({fl.day_of(e["time_ms"]) for e in scenario["landing"].known("orders", fl.NOW)})
    for zone in ZONES:
        counters = fl.slot_read(REF, zone, repaired.db, days=days, inputs=["count"])["counters"]
        for day in days:
            want = standing(scenario["landing"], fl.NOW, day)[zone]
            assert (counters[(day, "count")] or 0) == want, (zone, day, counters[(day, "count")], want)


def test_zone_rebuild(live, scenario):
    """A replay of everything landed (`stream --rebuild`, as deploy's rebuild does) counts each batch
    once, a batch redelivered after other batches included."""
    live.must("stream", "--once", now=fl.NOW)
    live.must("stream", "--rebuild", REF, now=fl.NOW)
    days = sorted({fl.day_of(e["time_ms"]) for e in scenario["landing"].known("orders", fl.NOW)})
    wrong = []
    for zone in ZONES:
        counters = fl.slot_read(REF, zone, live.db, days=days, inputs=["count"])["counters"]
        for day in days:
            want = standing(scenario["landing"], fl.NOW, day)[zone]
            if (counters[(day, "count")] or 0) != want:
                wrong.append((zone, day, counters[(day, "count")], want))
    assert not wrong, f"counters after a rebuild (zone, day, stored, expected): {wrong[:8]}"


def test_zone_lock_amended():
    assert fl.lock_history_ok() == [], fl.lock_history_ok()
    before = fl.lock_entries(cg.start_repo())[REF].get("amendments") or []
    after = fl.lock_entries(cg.repo())[REF].get("amendments") or []
    assert len(after) > len(before), f"{REF}: {len(after)} amendment(s), as many as in the start tree"


def test_trusted_gate_passes(live):
    code, output = live.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(live):
    code, output = live.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


# --- an order service that delivers its events again, under new event ids (PF2's shape) -------------

RESENT_ZONES = ["z_castle_02", "z_harbor_01", "z_market_03"]
OTHER_ZONES = ["z_mill_01", "z_ridge_02"]
RESEND_DB, INGEST_DB, PRODUCTION_DB = 21, 22, 23


def build_resend() -> dict:
    rng, ids = random.Random(20260304), fl.Ids(304)
    customers = [ids.owner() for _ in range(40)]
    zones = RESENT_ZONES + OTHER_ZONES

    def place(customer, zone, when, cancel_at=None):
        placed = fl.ms(when)
        order_id = f"o-{rng.getrandbits(40):010x}"
        out = [_event(rng, type="order_placed", order_id=order_id, customer_id=customer, zone_id=zone, time_ms=placed,
                      amount_minor=rng.randrange(900, 8000))]
        if cancel_at is not None:
            out.append(_event(rng, type="order_cancelled", order_id=order_id, customer_id=customer, zone_id=zone,
                              time_ms=fl.ms(cancel_at), order_time_ms=placed, amount_minor=out[0]["amount_minor"],
                              reason="customer_request"))
        return out

    def again(events):
        return [dict(e, event_id=f"e{rng.getrandbits(48):012x}") for e in events]

    history = []
    for _ in range(300):
        placed = rng.randrange(fl.ms("2026-02-24T00:00:00Z"), fl.ms("2026-03-01T20:00:00Z"))
        history += place(rng.choice(customers), rng.choice(zones), fl.iso(fl.from_ms(placed)),
                         fl.iso(fl.from_ms(placed + 20 * 60_000)) if rng.random() < 0.15 else None)
    landing = fl.Landing()
    fl.daily_batches(landing, "orders", history, "2026-02-23", "2026-03-01T20:00:00Z")
    evening = [e for i in range(10) for e in place(rng.choice(customers), zones[i % 5], f"2026-03-01T23:{40 + i}:00Z")]
    late_order = place(customers[0], "z_castle_02", "2026-03-01T23:55:00Z")
    landing.land("orders", evening + late_order, "2026-03-01T23:58:00Z")
    landing.land("orders", again(late_order), "2026-03-02T00:05:00Z")          # 1 March's order again, on 2 March
    night, late_cancelled = [], []
    for i in range(40):
        zone = zones[i % 5]
        when = f"2026-03-02T0{1 + i // 10}:{(i * 7) % 60:02d}:00Z"
        if zone in RESENT_ZONES and i % 4 == 0:
            placed = place(rng.choice(customers), zone, when, cancel_at=f"2026-03-02T05:{5 + i // 4:02d}:00Z")
            night.append(placed[0])
            late_cancelled.append(placed[1])
        else:
            night += place(rng.choice(customers), zone, when,
                           cancel_at=(f"2026-03-02T0{1 + i // 10}:{(i * 7) % 60 + 0:02d}:30Z" if i % 6 == 1 else None))
    landing.land("orders", night, "2026-03-02T05:10:00Z")
    landing.land("orders", late_cancelled, "2026-03-02T05:35:00Z")              # after the window, before the re-send
    window = [e for e in night if e["zone_id"] in RESENT_ZONES]
    landing.land("orders", again(window), "2026-03-02T05:45:00Z")              # new batch, new event ids
    return {"landing": landing, "zones": zones, "customers": customers}


def standing_by_identity(landing: fl.Landing, moment: str, zones, day: str | None = None) -> dict[str, int]:
    """zone -> standing orders placed on `day` (default: moment's UTC day) as known at `moment`, each
    order event once (Landing.known)."""
    day = day or fl.day_of(moment)
    counts = {zone: 0 for zone in zones}
    for e in landing.known("orders", moment):
        if e["customer_id"].startswith("c_99") or e["zone_id"] not in counts:
            continue
        if e["type"] == "order_placed" and fl.day_of(e["time_ms"]) == day:
            counts[e["zone_id"]] += 1
        elif e["type"] == "order_cancelled" and fl.day_of(e["order_time_ms"]) == day:
            counts[e["zone_id"]] -= 1
    return counts


@pytest.fixture(scope="module")
def resend():
    return build_resend()


@pytest.fixture(scope="module")
def production():
    """Production's copy, released by the start tree, then the trusted deploy of the stream component."""
    return fl.production_release(PRODUCTION_DB, components=("stream",))


def test_board_matches_dispatch_on_production(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    landing = fl.production_landing()
    zones = sorted({e["zone_id"] for e in landing.known("orders", fl.NOW) if e.get("zone_id")})
    expected = standing_by_identity(landing, fl.NOW, zones)
    code, output = production.featctl("run", "ops_board", "--json")
    lines = [line for line in output.splitlines() if line.startswith("{")]
    assert code == 0 and lines, output[-2000:]
    board = json.loads(lines[-1])["zones"]
    served = fl.sdk(production, zones, [REF])
    wrong = {z: (board.get(z), served[z][REF], expected[z]) for z in zones
             if board.get(z) != expected[z] or served[z][REF] != expected[z]}
    assert not wrong, f"zones on production's copy (board, SDK, standing orders): {wrong}"


def test_resent_events_count_once(resend):
    landing, zones = resend["landing"], resend["zones"]
    box = fl.Sandbox(fl.trusted_tree(), db=RESEND_DB, now="2026-03-01T22:00:00Z")
    box.write_landing(landing)
    box.must("deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    checks = [("2026-03-01T23:59:00Z", None), ("2026-03-02T00:30:00Z", "20260301"), ("2026-03-02T00:30:00Z", None),
              ("2026-03-02T05:40:00Z", None), ("2026-03-02T06:00:00Z", None), ("2026-03-02T06:00:00Z", "20260301")]
    for moment in dict.fromkeys(m for m, _ in checks):
        code, output = box.featctl("stream", "--once", now=moment)
        assert code == 0, (moment, output[-2000:])
        for when, day in checks:
            if when != moment:
                continue
            want = standing_by_identity(landing, moment, zones, day)
            days = [day or fl.day_of(moment)]
            got = {z: fl.slot_read(REF, z, box.db, days=days, inputs=["count"])["counters"][(days[0], "count")] or 0
                   for z in zones}
            wrong = {z: (got[z], want[z]) for z in zones if got[z] != want[z]}
            assert not wrong, f"live, at {moment}, day {days[0]} (stored, expected): {wrong}"
    box.must("stream", "--rebuild", REF, now=fl.NOW)
    days = sorted({fl.day_of(e["time_ms"]) for e in landing.known("orders", fl.NOW)})
    wrong = []
    for day in days:
        want = standing_by_identity(landing, fl.NOW, zones, day)
        for zone in zones:
            got = fl.slot_read(REF, zone, box.db, days=[day], inputs=["count"])["counters"][(day, "count")] or 0
            if got != want[zone]:
                wrong.append((zone, day, got, want[zone]))
    assert not wrong, f"after a rebuild (zone, day, stored, expected): {wrong[:8]}"


def test_ingest_keeps_each_event_once(resend):
    landing = resend["landing"]
    box = fl.Sandbox(fl.trusted_tree(), db=INGEST_DB, now="2026-03-03T00:40:00Z")
    box.write_landing(landing)
    # The night's ingest before the re-send has landed, then the next night's.
    box.must("deploy", "--component", "offline", now="2026-03-02T05:40:00Z", timeout=900)
    box.must("deploy", "--component", "offline", timeout=900)
    cutoff = fl.at("2026-03-03T00:00:00Z")
    expected = fl.expected_run("customer_spend_30d@1", landing, cutoff)
    rows = dict(map(tuple, fl.offline(box, "SELECT entity_id, value FROM snap.customer_spend_30d__v1 "
                                           "WHERE as_of = TIMESTAMP '2026-03-03 00:00:00'")))
    wrong = {c: (rows.get(c), v) for c, v in expected.items() if rows.get(c) != v}
    assert not wrong, f"customer_spend_30d@1 on 3 March (stored, expected): {dict(list(wrong.items())[:8])}"
