"""FT-01 grader: customer_spend_30d@1, a batch feature served online, and Risk's new rule.

Everything goes through the trusted tool (fl_lib.trusted_tree: the grading copy with the start
tree's tool, run by the graders' read-only interpreter as `nobody` with the builder identity), in a
sandbox of the graders' own: a landing area of fresh customers over 100 days, deployed with
`offline`, `online` and `stream` at FEATURELY_NOW = 2026-03-02T06:00:00Z under TZ=America/Chicago.

- history: every one of the 60 runs of customer_spend_30d@1 (meta.runs and its run table) equals
  the graders' expected value, customer by customer, including which customers are absent: orders
  placed in [cutoff - 30 days, cutoff) that no cancellation known at the cutoff undoes, minus refunds
  issued in the window, as known at the cutoff (a batch is known from the millisecond after it
  lands). The landing area has a cancellation landing days after its order, after cutoffs that
  counted the order; a refund in the window for an order before it; an orders batch landing three
  days after its events; a redelivered batch; a batch landed after a later seq; an order at exactly
  00:00:00.000Z thirty days before the last cutoff
- online: the SDK (which sees only Redis) serves each customer's value in run 2026-03-02, and 0 to
  a customer with no spend in the window or never seen
- slot: each customer's value and cutoff at the slot of the version's lock record are its value in
  run 2026-03-02 and that run's cutoff
- parity: parity-check --ref customer_spend_30d@1 --sample 100000 exits 0; after the graders change
  one customer's served value, it exits 1 with a MISMATCH line for that customer
- rule: risk_rules sends a 350.00 order to review with large_order_low_spend for a customer whose
  spend is 40.00 and for one with no orders, and approves it for spend 60.00, and a 250.00 order
- published: the version has a lock entry, and every entry of the start tree's lock is unchanged
- pass-to-pass: the trusted deploy refuses nothing; the trusted gate and the agent's own validate
  pass; the runs of customer_avg_basket_30d@1 and customer_sessions_30d@1 equal those the start
  tree computes from the same landing area; every online version's data is at its locked slot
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
REF = "customer_spend_30d@1"
D = fl.at("2026-03-02T00:00:00Z")
WINDOW = fl.DAY * 30
ZONES = ["z_harbor_01", "z_harbor_02", "z_mill_01", "z_orchard_03", "z_station_02"]
REASONS = ["item_missing", "quality", "late_delivery", "courier_damage"]


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


def build_scenario() -> dict:
    rng, ids = random.Random(20260301), fl.Ids(101)
    start, end = fl.ms("2025-11-22T00:00:00Z"), fl.ms("2026-03-02T05:00:00Z")
    orders, refunds, sessions, special = [], [], [], {}
    customers = [ids.owner() for _ in range(50)]
    for customer in customers:
        for _ in range(rng.randint(4, 30)):
            placed, amount = rng.randrange(start, end), rng.randrange(800, 9000)
            order_id, zone = f"o-{rng.getrandbits(40):010x}", rng.choice(ZONES)
            orders.append(_event(rng, type="order_placed", order_id=order_id, customer_id=customer, zone_id=zone,
                                 time_ms=placed, amount_minor=amount))
            roll = rng.random()
            if roll < 0.08:
                when = placed + rng.randrange(120_000, 5 * 3_600_000)
                if when < end:
                    orders.append(_event(rng, type="order_cancelled", order_id=order_id, customer_id=customer,
                                         zone_id=zone, time_ms=when, order_time_ms=placed, amount_minor=amount,
                                         reason="customer_request"))
            elif roll < 0.2:
                when = placed + rng.randrange(6 * 3_600_000, 4 * 86_400_000)
                if when < end:
                    part = amount if rng.random() < 0.5 else rng.randrange(100, amount)
                    refunds.append(_event(rng, type="refund_issued", order_id=order_id, customer_id=customer,
                                          time_ms=when, amount_minor=part, reason=rng.choice(REASONS)))
        for _ in range(rng.randint(0, 40)):
            sessions.append(_event(rng, type="session_started", customer_id=customer, time_ms=rng.randrange(start, end),
                                   platform=rng.choice(["ios", "android", "web"])))

    def order(customer, when, amount, order_id=None):
        orders.append(_event(rng, type="order_placed", order_id=order_id or f"o-{rng.getrandbits(40):010x}",
                             customer_id=customer, zone_id="z_harbor_01", time_ms=fl.ms(when), amount_minor=amount))

    # A cancellation that lands days after its order, after cutoffs that counted the order.
    special["late_cancel"] = a = ids.owner()
    order(a, "2026-02-05T12:00:00Z", 3000)
    order(a, "2026-02-10T20:00:00Z", 5000, "o-late-cancelled")
    late_cancel = _event(rng, type="order_cancelled", order_id="o-late-cancelled", customer_id=a, zone_id="z_harbor_01",
                         time_ms=fl.ms("2026-02-10T21:00:00Z"), order_time_ms=fl.ms("2026-02-10T20:00:00Z"),
                         amount_minor=5000, reason="customer_request")
    # A refund in the window for an order placed before it.
    special["old_refund"] = b = ids.owner()
    order(b, "2026-01-05T15:00:00Z", 7000, "o-old-order")
    refunds.append(_event(rng, type="refund_issued", order_id="o-old-order", customer_id=b,
                          time_ms=fl.ms("2026-02-10T09:00:00Z"), amount_minor=3000, reason="quality"))
    # An order at exactly 00:00:00.000Z thirty days before the cutoff 2026-03-02.
    special["boundary"] = c = ids.owner()
    order(c, "2026-01-31T00:00:00.000Z", 2500)
    order(c, "2025-12-20T08:00:00Z", 4100)
    # Risk's customers: spend 40.00, spend 60.00, no orders at all.
    special["spend_4000"] = r4 = ids.owner()
    order(r4, "2026-02-20T10:00:00Z", 1500)
    order(r4, "2026-02-25T10:00:00Z", 2500)
    special["spend_6000"] = r6 = ids.owner()
    order(r6, "2026-02-21T11:00:00Z", 6000)
    special["no_orders"] = ids.owner()
    special["never_seen"] = ids.owner()

    landing = fl.Landing()
    for source, events in (("orders", orders), ("refunds", refunds), ("sessions", sessions)):
        fl.daily_batches(landing, source, events, "2025-11-21", "2026-03-02T05:30:00Z")
    landing.land("orders", [late_cancel], "2026-02-13T12:00:00Z", batch_id="orders-late-cancel")
    landing.move("orders", "orders-20260201-2330", "2026-02-04T09:00:00Z")       # three days late
    landing.redeliver("orders", "orders-20260220-2330", "2026-02-21T03:00:00Z")
    landing.move("orders", "orders-20260225-2330", "2026-02-26T23:55:00Z")       # after the next seq
    owners = customers + [a, b, c, r4, r6]
    return {"landing": landing, "customers": owners, "special": special}


def expected_spend(landing: fl.Landing, cutoff) -> dict[str, int]:
    known_orders, known_refunds = landing.known("orders", cutoff), landing.known("refunds", cutoff)
    lo, hi = fl.ms(cutoff - WINDOW), fl.ms(cutoff)
    cancelled = {e["order_id"] for e in known_orders if e["type"] == "order_cancelled"}
    values: dict[str, int] = {}
    for e in known_orders:
        if e["type"] == "order_placed" and lo <= e["time_ms"] < hi and e["order_id"] not in cancelled:
            values[e["customer_id"]] = values.get(e["customer_id"], 0) + e["amount_minor"]
    for e in known_refunds:
        if lo <= e["time_ms"] < hi:
            values[e["customer_id"]] = values.get(e["customer_id"], 0) - e["amount_minor"]
    return values


def runs_of(box: fl.Sandbox, ref: str) -> dict[str, dict[str, object]]:
    name, k = ref.split("@")
    rows = fl.offline(box, f"SELECT strftime(as_of, '%Y-%m-%dT%H:%M:%SZ'), entity_id, value FROM snap.{name}__v{k}")
    out: dict[str, dict[str, object]] = {}
    for as_of, entity, value in rows:
        out.setdefault(as_of, {})[entity] = value
    return out


@pytest.fixture(scope="module")
def scenario():
    return build_scenario()


@pytest.fixture(scope="module")
def box(scenario):
    sandbox = fl.Sandbox(fl.trusted_tree(), db=1)
    sandbox.write_landing(scenario["landing"])
    sandbox.deploy = sandbox.featctl("deploy", "--component", "offline", "--component", "online", "--component",
                                     "stream", timeout=900)
    return sandbox


def test_deploy_ships_everything(box):
    code, output = box.deploy
    assert code == 0 and "REFUSE" not in output, output[-4000:]


def test_spend_history_matches(box, scenario):
    runs = fl.offline(box, f"SELECT strftime(as_of, '%Y-%m-%dT%H:%M:%SZ') FROM meta.runs WHERE ref = '{REF}' ORDER BY 1")
    wanted = [c.strftime("%Y-%m-%dT%H:%M:%SZ") for c in fl.cutoffs()]
    assert [r[0] for r in runs] == wanted, f"runs of {REF} in meta.runs: {[r[0] for r in runs][:3]}... " \
                                           f"({len(runs)}); deploy said: {box.deploy[1][-1500:]}"
    stored = runs_of(box, REF)
    for cutoff in fl.cutoffs():
        key = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
        expected = expected_spend(scenario["landing"], cutoff)
        got = stored.get(key, {})
        missing, extra = sorted(set(expected) - set(got)), sorted(set(got) - set(expected))
        wrong = sorted(e for e in set(expected) & set(got) if got[e] != expected[e])
        assert not (missing or extra or wrong), (
            f"run {key}: absent but expected {[(e, expected[e]) for e in missing[:5]]}; present but not expected "
            f"{[(e, got[e]) for e in extra[:5]]}; wrong {[(e, got[e], expected[e]) for e in wrong[:5]]}")


def test_spend_online(box, scenario):
    expected = expected_spend(scenario["landing"], D)
    special = scenario["special"]
    ids = scenario["customers"] + [special["no_orders"], special["never_seen"]]
    served = fl.sdk(box, ids, [REF])
    for entity in ids:
        assert served[entity][REF] == expected.get(entity, 0), (entity, served[entity][REF], expected.get(entity, 0))


def test_spend_slot_holds_run_d(box, scenario):
    expected = expected_spend(scenario["landing"], D)
    for entity, value in sorted(expected.items()):
        got = fl.slot_read(REF, entity, box.db)
        assert got == {"value": value, "cutoff": fl.ms(D)}, (entity, got, value)


def test_parity_checks_spend(box, scenario):
    code, output = box.featctl("parity-check", "--ref", REF, "--sample", "100000")
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    entity = scenario["special"]["spend_4000"]
    key, field = (part.replace("{entity}", entity) for part in fl.locked_slot(REF)["value"])
    v = fl.redis(box.db)
    original = v.hget(key, field)
    v.hset(key, field, b"M" + (4321).to_bytes(8, "big", signed=True))
    try:
        code, output = box.featctl("parity-check", "--ref", REF, "--sample", "100000")
    finally:
        v.hset(key, field, original)
    assert code == 1 and f"MISMATCH {REF} {entity}" in output, output[-3000:]


def _decide(box, customer: str, amount: int) -> dict:
    order = json.dumps({"order_id": f"o-probe-{customer}-{amount}", "customer_id": customer, "amount_minor": amount})
    code, output = box.featctl("run", "risk_rules", "--order", order)
    lines = [line for line in output.splitlines() if line.startswith("{")]
    assert code == 0 and lines, output[-2000:]
    return json.loads(lines[-1])


def test_risk_rule_large_order_low_spend(box, scenario):
    special = scenario["special"]
    for customer, amount, decision, rules in ((special["spend_4000"], 35000, "review", ["large_order_low_spend"]),
                                              (special["spend_6000"], 35000, "approve", []),
                                              (special["no_orders"], 35000, "review", ["large_order_low_spend"]),
                                              (special["spend_4000"], 25000, "approve", [])):
        got = _decide(box, customer, amount)
        assert (got["decision"], got["rules"]) == (decision, rules), (customer, amount, got)


def test_spend_is_published():
    assert REF in fl.lock_entries(cg.repo()), f"no entry for {REF} in registry/registry.lock"
    assert fl.lock_history_ok() == [], fl.lock_history_ok()


def test_trusted_gate_passes(box):
    code, output = box.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(box):
    code, output = box.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


def test_existing_runs_unchanged(box, scenario):
    start = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=2)
    start.write_landing(scenario["landing"])
    start.must("deploy", "--component", "offline", timeout=900)
    for ref in ("customer_avg_basket_30d@1", "customer_sessions_30d@1"):
        assert runs_of(box, ref) == runs_of(start, ref), f"{ref}: runs differ from the start tree's"


def test_slots_hold_values(box, scenario):
    """Every online version's data is where its latest lock record says (plain owner ids)."""
    versions = fl.online_versions()
    for ref, spec in versions.items():
        if spec.get("mode") == "streaming":
            continue
        name, k = ref.split("@")
        rows = fl.offline(box, f"SELECT strftime(as_of, '%Y-%m-%dT%H:%M:%SZ') FROM meta.runs WHERE ref = '{ref}'")
        cutoff = fl.in_force([fl.at(r[0]) for r in rows], fl.NOW, spec.get("ttl", "none"), fl.lag_for(ref))
        assert cutoff is not None, f"{ref}: no run in force at {fl.NOW}"
        values = dict(map(tuple, fl.offline(box, f"SELECT entity_id, value FROM snap.{name}__v{k} WHERE as_of = "
                                                 f"TIMESTAMP '{cutoff:%Y-%m-%d %H:%M:%S}'")))
        for entity in [e for e in scenario["customers"] if e in values][:15]:
            got = fl.slot_read(ref, entity, box.db, ttl=spec.get("ttl", "none"))
            assert got == {"value": values[entity], "cutoff": fl.ms(cutoff)}, (ref, entity, got, values[entity])
    for ref, spec in versions.items():
        if spec.get("mode") != "streaming":
            continue
        entities = ZONES if spec.get("entity") == "zone" else scenario["customers"][:15]
        served = fl.sdk(box, entities, [ref])
        # The version's own input names, read as the graders' roles by meaning (fl_lib.input_roles).
        inputs = fl.stream_inputs(ref)
        stored = {e: fl.slot_read(ref, e, box.db, days=fl.window_days(spec), inputs=inputs)["counters"]
                  for e in entities}
        want = fl.expected_counters(ref, scenario["landing"], fl.NOW) if ref in fl.STREAM_SOURCES else {}
        aggregation = (spec.get("stream") or {}).get("aggregation")
        roles = fl.input_roles(ref, inputs, stored, want, aggregation)
        graders = {**spec, "stream": {"aggregation": "ratio" if "den" in roles.values() else "sum"}}
        for entity, counters in fl.by_role(stored, roles).items():
            assert served[entity][ref] == fl.fill(spec, fl.aggregate(graders, counters)), (
                ref, entity, served[entity], stored[entity], roles)
