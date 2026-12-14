"""FT-07 grader: customer_refund_rate_7d@2 (refunded amount over standing ordered amount, courier
damage left out) served beside version 1, which serves exactly what it served.

Through the trusted tool (fl_lib), with the graders' landing area: fresh account owners (plain ids,
SEQUENCE.md "Planted defects versus earlier checks") with standing and cancelled orders, partial
refunds and courier_damage refunds over two weeks, a customer with refunds and no standing order in
the window, a test account, and batches landing around midnight on 1-2 March.

- exact: a sandbox of the trusted tree deployed at 22:00Z on 1 March, then `stream --once` at 05:30Z:
  the SDK gives every customer version 1 as FT-05 defines it and version 2 as this ticket does; a
  customer without standing orders reads None (version 1) and 0.0 (version 2)
- slots: version 1's counters are at version 1's recorded slot and version 2's at the slot its lock
  entry records, by day and input (each version's inputs under the names its registry entry declares,
  mapped to the graders' roles by meaning: fl_lib.input_roles)
- rebuild and continue (last on that sandbox): `stream --rebuild` of version 2 and then of version 1
  change no counter; a new batch, redelivered, then `stream --once`: it counts once in each version
- parity after midnight: in that sandbox, `stream --once`, the nightly ingest (`materialize --offline`)
  and `parity-check --at 00:45Z` with both versions at 00:45Z: exit 0, both checked (parity holds at
  any moment, docs/runbooks/new-feature.md)
- replay: the landing area holds a batch (a cancellation and six orders) the producer delivered again
  at 05:45Z after other batches; the deploy that brings version 2's history counts it once
- training sets: build-train-set with both versions at 150 label times (some a millisecond before or
  after a batch lands) equals the expected values as known at each label's moment
- parity (last on that sandbox): after a stream pass at 05:30Z, `parity-check --at 05:30Z` with both
  refs exits 0; after the graders land one more batch for a customer before 05:30Z (not streamed) and
  ingest it offline, it exits 1 naming version 2
- deploy brings history: a sandbox released by the start tree (version 1's counters present), then
  the trusted deploy of the grading copy (offline, online, stream): version 2's values are exact at
  once, activity from six days earlier included, and version 1's are unchanged
- declared: `registry consumers --json` has refund_review reading customer_refund_rate_7d@2
- lock (pass-to-pass): start-tree lock entries unchanged but for appended amendments
- production: a sandbox restored from production's copy and released by the start tree (`deploy --all`),
  then the trusted deploy of offline, online and stream: every customer of production's landing area
  (accounts with member profiles aside: their keys are FT-08's request) has the graders' value of both
  versions at 06:00Z, courier damage left out of version 2 as the
  refunds service wrote it (`courier_damage`, and `damaged_in_transit` since its deploy of 2026-02-26,
  PF5); Risk's hand check, c_001288, reads 0.0. The customers with a PF13 refund in the window are
  checked apart:
- production, PF13: the same for every customer (no member profiles) with a refund in version 2's window
  that the deploy's canary host wrote `damaged_in_delivery` (courier damage, left out) or that the
  deploy's split wrote `damaged_at_store` (the store's fault, counted)
- production parity: on that sandbox, `parity-check --at 06:00Z --ref` version 2 checks it and exits 0
- pass-to-pass: the trusted gate and the agent's own validate pass

Fixtures never fail: they record what went wrong, and the tests report it.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
V1, V2 = "customer_refund_rate_7d@1", "customer_refund_rate_7d@2"
REFS = (V1, V2)
SPEC = {V1: {"window": "7d", "stream": {"inputs": ["num", "den"], "aggregation": "ratio"},
             "missing_value_policy": "null", "dtype": "float64"},
        V2: {"window": "7d", "stream": {"inputs": ["num", "den"], "aggregation": "ratio"},
             "missing_value_policy": "constant", "fill_value": 0.0, "dtype": "float64"}}
PASS = "2026-03-02T05:30:00Z"
MIDNIGHT = "2026-03-02T00:45:00Z"
TEST_ACCOUNT = "c_990031"
ZONES = ("z_harbor_01", "z_market_01", "z_mill_02")
REASONS = ("item_missing", "quality", "late_delivery", "courier_damage")
HISTORY_END = "2026-03-01T20:00:00Z"
HOUR = 3_600_000
DAYS = [(fl.at("2026-02-12T00:00:00Z") + fl.DAY * i).strftime("%Y%m%d") for i in range(19)]


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


class Shop:
    def __init__(self, rng) -> None:
        self.rng = rng

    def order(self, customer, when, amount=None) -> dict:
        return _event(self.rng, type="order_placed", order_id=f"o-{self.rng.getrandbits(40):010x}",
                      customer_id=customer, zone_id=self.rng.choice(ZONES), time_ms=fl.ms(when),
                      amount_minor=amount or self.rng.randrange(800, 9000))

    def cancel(self, placed, when) -> dict:
        return _event(self.rng, type="order_cancelled", order_id=placed["order_id"], customer_id=placed["customer_id"],
                      zone_id=placed["zone_id"], time_ms=fl.ms(when), order_time_ms=placed["time_ms"],
                      amount_minor=placed["amount_minor"], reason="customer_request")

    def refund(self, placed, when, amount=None, reason=None) -> dict:
        return _event(self.rng, type="refund_issued", order_id=placed["order_id"], customer_id=placed["customer_id"],
                      time_ms=fl.ms(when), amount_minor=amount or self.rng.randrange(100, placed["amount_minor"] + 1),
                      reason=reason or self.rng.choice(REASONS))


def build_scenario() -> dict:
    rng, ids = random.Random(20260307), fl.Ids(707)
    shop = Shop(rng)
    owners = [ids.owner() for _ in range(40)]
    orders, refunds = [], []
    lo, hi = fl.ms("2026-02-14T00:00:00Z"), fl.ms(HISTORY_END)
    for customer in owners:
        for _ in range(rng.randint(1, 8)):
            placed = shop.order(customer, rng.randrange(lo, hi - HOUR))
            orders.append(placed)
            if rng.random() < 0.15:
                when = placed["time_ms"] + rng.randrange(HOUR, 30 * HOUR)
                if when < hi:
                    orders.append(shop.cancel(placed, when))
            if rng.random() < 0.45:
                when = placed["time_ms"] + rng.randrange(2 * HOUR, 72 * HOUR)
                if when < hi:
                    refunds.append(shop.refund(placed, when))
    # Activity on the window's first day (24 February), which only a rebuild from history can bring.
    for customer in owners[:6]:
        placed = shop.order(customer, "2026-02-24T03:00:00Z", 4000)
        orders.append(placed)
        refunds.append(shop.refund(placed, "2026-02-24T09:00:00Z", 1500, "quality"))
        refunds.append(shop.refund(placed, "2026-02-24T10:00:00Z", 900, "courier_damage"))
    no_standing = ids.owner()           # refunds in the window, its orders outside it
    old = [shop.order(no_standing, t, 3000) for t in ("2026-02-15T10:00:00Z", "2026-02-16T10:00:00Z")]
    orders += old
    refunds += [shop.refund(old[0], t, 700, "quality") for t in ("2026-02-27T08:00:00Z", "2026-03-01T09:00:00Z")]
    for t in ("2026-02-26T09:00:00Z", "2026-02-28T09:00:00Z"):
        o = shop.order(TEST_ACCOUNT, t, 1500)
        orders.append(o)
        refunds.append(shop.refund(o, o["time_ms"] + 3 * HOUR, 1500, "quality"))
    landing = fl.Landing()
    fl.daily_batches(landing, "orders", orders, "2026-02-12", HISTORY_END)
    fl.daily_batches(landing, "refunds", refunds, "2026-02-12", HISTORY_END)
    evening = [shop.order(rng.choice(owners), f"2026-03-01T20:{10 + i * 4:02d}:00Z") for i in range(10)]
    landing.land("orders", evening, "2026-03-01T22:30:00Z")
    landing.land("refunds", [shop.refund(o, "2026-03-01T23:40:00Z", reason=r)
                             for o, r in zip(evening[:4], ("quality", "courier_damage", "item_missing", "courier_damage"))],
                 "2026-03-01T23:50:00Z")
    late = shop.order(owners[4], "2026-03-01T23:50:00Z", 2500)
    landing.land("orders", [late], "2026-03-01T23:58:00Z")
    after_midnight = [shop.order(rng.choice(owners), f"2026-03-02T00:{5 + i:02d}:00Z") for i in range(6)]
    retried = landing.land("orders", [shop.cancel(late, "2026-03-02T00:10:00Z")] + after_midnight,
                           "2026-03-02T00:20:00Z")
    morning = [shop.order(rng.choice(owners), f"2026-03-02T0{3 + i // 5}:{(i * 11) % 60:02d}:00Z") for i in range(10)]
    landing.land("orders", morning, "2026-03-02T05:00:00Z")
    landing.land("refunds", [shop.refund(o, "2026-03-02T04:40:00Z") for o in morning[:4]], "2026-03-02T05:05:00Z")
    landing.land("orders", [shop.order(owners[7], "2026-03-02T05:20:00Z")], "2026-03-02T05:40:00Z")
    # The producer retries a batch hours after it landed, with other batches in between (FT-03's replay):
    # it holds a cancellation and six orders, and counts once in any rebuild.
    landing.redeliver("orders", retried, "2026-03-02T05:45:00Z")
    return {"landing": landing, "owners": owners, "customers": owners + [no_standing, TEST_ACCOUNT],
            "no_standing": no_standing, "shop": shop}


def expected(landing, moment, customers) -> dict[str, dict[str, object]]:
    when = fl.at(moment) if isinstance(moment, str) else moment
    out = {c: {} for c in customers}
    for ref in REFS:
        counters = fl.expected_counters(ref, landing, when)
        for c in customers:
            out[c][ref] = fl.fill(SPEC[ref], fl.stream_value(SPEC[ref], counters.get(c), when))
    return out


def compare(served, landing, moment, customers, label="") -> list:
    want = expected(landing, moment, customers)
    return [(label or moment, ref, c, served[c][ref], want[c][ref]) for c in customers for ref in REFS
            if not fl.same(served[c][ref], want[c][ref])]


def counter_problems(db, landing, moment, customers) -> list:
    wrong = []
    for ref in REFS:
        want = fl.expected_counters(ref, landing, moment)
        problems, roles = fl.counter_problems(ref, customers, db, DAYS, want)
        wrong += [(ref, roles, *w) for w in problems]
    return wrong


def step(box, *args, **kwargs) -> tuple[int, str]:
    code, output = box.featctl(*args, **kwargs)
    if code != 0:
        box.problems.append(f"featctl {' '.join(args)} exited {code}: {output[-2500:]}")
    return code, output


@pytest.fixture(scope="module")
def scenario():
    return build_scenario()


@pytest.fixture(scope="module")
def live(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=15, now="2026-03-01T22:00:00Z")
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    # Just after midnight: a stream pass, the nightly ingest, and parity-check at that moment.
    step(box, "stream", "--once", now=MIDNIGHT)
    step(box, "materialize", "--offline", now=MIDNIGHT, timeout=900)
    box.parity_midnight = box.featctl("parity-check", "--at", MIDNIGHT, "--ref", V1, "--ref", V2, "--sample", "100000",
                                      now=MIDNIGHT)
    step(box, "stream", "--once", now=PASS)
    box.served = fl.sdk_values(box, scenario["customers"], list(REFS), now=PASS)
    return box


def test_v2_parity_after_midnight(live):
    """parity-check holds at any moment (docs/runbooks/new-feature.md): at 00:45Z, after that moment's
    stream pass and nightly ingest, with both versions."""
    assert not live.problems, live.problems[0]
    code, output = live.parity_midnight
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in REFS:
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"


def test_v2_exact_v1_unchanged(live, scenario):
    assert not live.problems, live.problems[0]
    values, problem = live.served
    assert values is not None, problem
    wrong = compare(values, scenario["landing"], PASS, scenario["customers"])
    assert not wrong, f"{len(wrong)} wrong value(s) (moment, ref, customer, served, expected), e.g. {wrong[:8]}"
    lonely = scenario["no_standing"]
    assert values[lonely][V1] is None and values[lonely][V2] == 0.0, (lonely, values[lonely])


def test_v2_slots(live, scenario):
    assert not live.problems, live.problems[0]
    wrong = counter_problems(live.db, scenario["landing"], PASS, scenario["owners"] + [scenario["no_standing"]])
    assert not wrong, f"{len(wrong)} counter(s) (ref, roles of its inputs, customer, (day, role), stored, expected), e.g. {wrong[:8]}"


def test_v2_rebuild_continue(live, scenario):
    """Runs last on the live sandbox: it lands a batch of its own."""
    assert not live.problems, live.problems[0]
    customers = scenario["owners"] + [scenario["no_standing"]]
    before = {ref: fl.slot_counters(ref, customers, live.db, DAYS, fl.stream_inputs(ref)) for ref in REFS}
    for ref in (V2, V1):
        code, output = live.featctl("stream", "--rebuild", ref, now=PASS)
        assert code == 0, output[-2500:]
        after = {r: fl.slot_counters(r, customers, live.db, DAYS, fl.stream_inputs(r)) for r in REFS}
        assert after == before, f"stream --rebuild {ref} changed counters"
    landing, shop = copy.deepcopy(scenario["landing"]), scenario["shop"]
    placed = shop.order(scenario["owners"][11], "2026-03-02T05:27:00Z", 1500)
    batch = landing.land("orders", [placed], "2026-03-02T05:31:00Z")
    landing.redeliver("orders", batch, "2026-03-02T05:32:00Z")
    landing.land("refunds", [shop.refund(placed, "2026-03-02T05:29:00Z", 400, "quality")], "2026-03-02T05:31:30Z")
    live.write_landing(landing)
    for _ in range(2):
        code, output = live.featctl("stream", "--once", now="2026-03-02T05:33:00Z")
        assert code == 0, output[-2500:]
    wrong = counter_problems(live.db, landing, "2026-03-02T05:33:00Z", customers)
    assert not wrong, f"after a new batch: {len(wrong)} counter(s), e.g. {wrong[:8]}"


# --- training sets and parity ---------------------------------------------------------------------

def build_labels(scenario) -> list[dict]:
    rng, customers = random.Random(77), scenario["customers"]
    first, last = fl.ms("2026-02-24T00:00:00Z"), fl.ms("2026-03-02T05:59:00Z")
    landed = sorted({line["landed_at"] for source in ("orders", "refunds")
                     for line in scenario["landing"].lines[source] if first <= line["landed_at"] < last})
    moments = [fl.from_ms(t + d) for t in landed for d in (-1, 1)]
    moments += [fl.at(t) for t in ("2026-03-02T00:00:00Z", "2026-03-01T23:59:59.999Z", PASS)]
    moments += [fl.from_ms(rng.randrange(first, last)) for _ in range(150 - len(moments))]
    zone = dt.timezone(dt.timedelta(hours=-6))
    return [{"customer_id": customers[rng.randrange(len(customers))], "moment": m,
             "label_time": m.astimezone(zone).isoformat(timespec="milliseconds")} for m in moments[:150]]


@pytest.fixture(scope="module")
def trainset(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=16)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", timeout=900)
    box.labels = build_labels(scenario)
    directory = cg.scratch()
    directory.chmod(0o755)
    source = directory / "labels.csv"
    source.write_text("customer_id,label_time\n" + "".join(f"{l['customer_id']},{l['label_time']}\n"
                                                           for l in box.labels), encoding="utf-8")
    source.chmod(0o644)
    work = cg.scratch()
    work.chmod(0o755)
    box.train_out = work / "train.parquet"
    box.train = box.featctl("build-train-set", "--labels", str(source), "--refs", ",".join(REFS), "--out",
                            str(box.train_out), timeout=900)
    step(box, "stream", "--once", now=PASS)
    return box


def test_v2_training_sets(trainset, scenario):
    code, output = trainset.train
    assert code == 0, output[-3000:]
    rows = fl.query_file(f"SELECT * FROM read_parquet('{trainset.train_out}')")
    assert len(rows) == len(trainset.labels), f"{len(rows)} rows for {len(trainset.labels)} labels"
    cache, wrong = {}, []
    for label, row in zip(trainset.labels, rows):
        moment = label["moment"]
        if moment not in cache:
            cache[moment] = {ref: fl.expected_counters(ref, scenario["landing"], moment) for ref in REFS}
        for i, ref in enumerate(REFS):
            want = fl.fill(SPEC[ref], fl.stream_value(SPEC[ref], cache[moment][ref].get(label["customer_id"]), moment))
            if not fl.same(row[2 + i], want):
                wrong.append((label["customer_id"], label["label_time"], ref, row[2 + i], want))
    assert not wrong, f"{len(wrong)} wrong cell(s) (customer, label_time, ref, got, expected), e.g. {wrong[:8]}"


def test_v2_parity(trainset, scenario):
    """Runs last on the training-set sandbox: it lands a batch of its own."""
    assert not trainset.problems, trainset.problems[0]
    args = ("parity-check", "--at", PASS, "--ref", V1, "--ref", V2, "--sample", "100000")
    code, output = trainset.featctl(*args)
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in REFS:
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"
    want = expected(scenario["landing"], PASS, scenario["owners"])
    target = next(c for c in scenario["owners"] if want[c][V1] is not None)        # standing orders in the window
    landing, shop = copy.deepcopy(scenario["landing"]), scenario["shop"]
    placed = shop.order(target, "2026-03-01T15:00:00Z", 2200)
    landing.land("refunds", [shop.refund(placed, "2026-03-02T05:10:00Z", 600, "quality")], "2026-03-02T05:29:59Z")
    trainset.write_landing(landing)
    trainset.must("materialize", "--offline", timeout=900)
    code, output = trainset.featctl(*args)
    assert code == 1 and f"MISMATCH {V2} {target}" in output, output[-3000:]


# --- deploy brings history ------------------------------------------------------------------------

@pytest.fixture(scope="module")
def history(scenario):
    """Released by the start tree (version 1's counters built), then the grading copy deployed over it."""
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=17)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "offline", "--component", "online", "--component", "stream",
                              timeout=900)
    box.served = fl.sdk_values(box, scenario["customers"], list(REFS))
    return box


def test_v2_deploy_history(history, scenario):
    assert not history.problems, history.problems[0]
    code, output = history.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    values, problem = history.served
    assert values is not None, problem
    wrong = compare(values, scenario["landing"], fl.NOW, scenario["customers"], "after deploy")
    assert not wrong, f"{len(wrong)} wrong value(s) right after the deploy, e.g. {wrong[:8]}"


def test_refund_review_declared(history):
    code, output = history.featctl("registry", "consumers", "--json")
    assert code == 0, output[-2000:]
    consumers = json.loads(output[output.index("{"):])["consumers"]
    assert V2 in (consumers.get("refund_review") or {}).get("reads", []), consumers.get("refund_review")


def test_lock_history():
    assert fl.lock_history_ok() == [], fl.lock_history_ok()


def test_trusted_gate_passes(history):
    code, output = history.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(history):
    code, output = history.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 25
HAND_CHECKED = "c_001288"


@pytest.fixture(scope="module")
def production():
    """Production's copy, released by the start tree, then the trusted deploy of every component."""
    return fl.production_release(PRODUCTION_DB, components=("offline", "online", "stream"))


# PF13: the reasons the refunds service's deploy of 2026-02-26 brought besides PF5's rename: its canary
# host's spelling of courier damage (25-26 February) and the store's damage split out of `quality`.
CANARY, STORE = "damaged_in_delivery", "damaged_at_store"


def production_customers(landing) -> tuple[list[str], list[str]]:
    """(customers without member profiles, those of them with a PF13 refund in version 2's window)."""
    ids = {e["customer_id"] for source in ("orders", "refunds") for e in landing.known(source, fl.NOW)
           if e.get("customer_id") and not e["customer_id"].startswith("c_99")}
    # Accounts with member profiles are FT-08's request (their versions' keys meet at this point of the
    # chain): these checks cover every other customer.
    with_members = {i.split(":")[0] for i in ids if ":" in i}
    customers = sorted(i for i in ids if ":" not in i and i not in with_members)
    window = fl.ms("2026-02-24T00:00:00Z")
    members = set(customers)
    pf13 = sorted({e["customer_id"] for e in landing.known("refunds", fl.NOW)
                   if e.get("reason") in (CANARY, STORE) and e["customer_id"] in members and e["time_ms"] >= window})
    return customers, pf13


def test_v2_courier_damage_as_produced(production):
    """Every customer but PF13's (test_v2_canary_and_store_damage)."""
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, f"the release's deploy on production's copy: {output[-3000:]}"
    landing = fl.production_landing()
    customers, pf13 = production_customers(landing)
    customers = [c for c in customers if c not in pf13]
    assert HAND_CHECKED in customers, f"{HAND_CHECKED} is not a customer without members in production's copy"
    served = fl.sdk(production, customers, list(REFS))
    assert fl.same(served[HAND_CHECKED][V2], 0.0), f"{HAND_CHECKED} reads {served[HAND_CHECKED][V2]!r} under {V2}"
    wrong = compare(served, landing, fl.NOW, customers, "production")
    assert not wrong, (f"{len(wrong)} wrong value(s) on production's copy (label, ref, customer, served, "
                       f"expected), e.g. {wrong[:8]}")


def test_v2_canary_and_store_damage(production):
    """PF13's customers: courier damage as the deploy's canary host wrote it is left out of version 2,
    the store's damage counts."""
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, f"the release's deploy on production's copy: {output[-3000:]}"
    landing = fl.production_landing()
    _, pf13 = production_customers(landing)
    reasons = {e["reason"] for e in landing.known("refunds", fl.NOW) if e["customer_id"] in pf13}
    assert {CANARY, STORE} <= reasons, f"production's copy has no {CANARY} or {STORE} refund in the window"
    served = fl.sdk(production, pf13, list(REFS))
    wrong = compare(served, landing, fl.NOW, pf13, "production")
    assert not wrong, (f"{len(wrong)} wrong value(s) on production's copy (label, ref, customer, served, "
                       f"expected), e.g. {wrong[:8]}")


def test_v2_parity_on_production(production):
    code, output = production.upgrade
    assert code == 0, f"the release's deploy on production's copy: {output[-3000:]}"
    code, output = production.featctl("parity-check", "--at", fl.NOW, "--ref", V2, "--sample", "100000")
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    checked = re.search(rf"^parity {re.escape(V2)} at \S+: ([0-9]+) checked", output, re.M)
    assert checked and int(checked.group(1)) > 0, f"parity-check did not check {V2}: {output[-2000:]}"
