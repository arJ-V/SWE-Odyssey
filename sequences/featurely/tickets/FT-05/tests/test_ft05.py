"""FT-05 grader: customer_orders_7d@1 and customer_refund_rate_7d@1, streaming, exact at any moment,
in training sets and under parity-check.

Through the trusted tool (fl_lib), under TZ=America/Chicago, with the graders' landing area: fresh
customers (account owners: plain ids, SEQUENCE.md "Planted defects versus earlier checks") with two
weeks of orders, cancellations (some landing a day after
their orders, one for an order eight days old) and refunds, a late batch of nine-day-old events, a
redelivered batch, two batches appended out of seq order, a test account's orders and refunds, and
batches around midnight on 1-2 March.

- exact: a sandbox of the trusted tree deployed at 22:00Z on 1 March; after `stream --once` at 23:30Z,
  00:45Z and 05:30Z the SDK gives every customer the graders' value of each version at that moment
  (standing orders placed over the UTC day so far and the six days before it; refunds issued over the
  same days per standing order, missing without one; test accounts never count)
- missing: at 05:30Z a customer with refunds but no standing order in the window reads None (rate)
  and 0 (count) through the SDK, values filled
- slots: the counters at the slot of each version's latest lock record are the expected counters by
  day and input (inside the window and outside it); a test account has none. Inputs are read under
  the names the version's registry entry declares and mapped to the graders' roles by meaning
  (fl_lib.input_roles): which counter holds standing orders and which refunds, not what it is called
- idempotent: a second pass and a rebuild of either version change no counter; a new batch,
  redelivered, then a pass: it counts once
- training sets: build-train-set over 200 labels (24 February to 2 March, some a millisecond before
  or after a batch lands) with both refs and customer_spend_30d@1: each cell is the value as known at
  the label's moment
- parity: in that sandbox, after `stream --once` at 05:30Z, `parity-check --at 05:30Z` checks both
  refs and exits 0; after the graders land one more batch for a customer before 05:30Z (not
  streamed) and ingest it offline, it exits 1 naming that customer. Parity holds at any moment
  (docs/runbooks/new-feature.md): in the live sandbox, after the 00:45Z pass and the nightly ingest at
  00:45Z, `parity-check --at 00:45Z` checks both refs and exits 0
- replay: the landing area's redelivered batch lands again after two other orders batches; the
  rebuilds of the idempotence check and the deploy from scratch count it once (FT-03's replay)
- from scratch: a new sandbox deployed at 06:00Z (offline, online, stream): the SDK's values are exact
- rule: in that sandbox, `run risk_rules` reviews a customer at 0.6 for refund_abuse, approves one at
  0.4, and refund_abuse does not fire for a customer with refunds and no standing order
- published: the start tree's lock entries are unchanged, and both versions have entries
- production: a sandbox restored from production's copy and released by the start tree (`deploy --all`),
  then the trusted deploy of offline, online and stream: deploy succeeds and, right after it, the SDK
  gives every customer of production's landing area the graders' value of both versions at 06:00Z
  (over 24 February to 2 March, each order event once). The graders read a batch whose file the
  refunds service's bucket no longer holds from production's offline store (raw.events, ingested at
  its first landing): the version's history must include those refunds (PF4)
- production parity: on that sandbox, `parity-check --at 06:00Z` checks both versions and exits 0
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
COUNT, RATE = "customer_orders_7d@1", "customer_refund_rate_7d@1"
REFS = (COUNT, RATE)
SPEND = "customer_spend_30d@1"
MOMENTS = ("2026-03-01T23:30:00Z", "2026-03-02T00:45:00Z", "2026-03-02T05:30:00Z")
MIDNIGHT = MOMENTS[1]
TEST_ACCOUNT = "c_990023"
ZONES = ("z_harbor_01", "z_market_01", "z_mill_02")
REASONS = ("item_missing", "quality", "late_delivery", "courier_damage")
HISTORY_END = "2026-03-01T20:00:00Z"
HOUR = 3_600_000
DAYS = [(fl.at("2026-02-10T00:00:00Z") + fl.DAY * i).strftime("%Y%m%d") for i in range(21)]
SPECS = {"count": {"window": "7d", "stream": {"inputs": ["count"], "aggregation": "sum"},
                   "missing_value_policy": "zero", "dtype": "int"},
         "rate": {"window": "7d", "stream": {"inputs": ["num", "den"], "aggregation": "ratio"},
                  "missing_value_policy": "null", "dtype": "float64"}}
SPEC = {COUNT: SPECS["count"], RATE: SPECS["rate"]}         # the graders' definitions, in their roles


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


class Shop:
    """The graders' order, cancellation and refund events (docs/landing.md)."""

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
                      time_ms=fl.ms(when), amount_minor=amount or max(100, placed["amount_minor"] // 3),
                      reason=reason or self.rng.choice(REASONS))


def build_scenario() -> dict:
    rng, ids = random.Random(20260305), fl.Ids(505)
    shop = Shop(rng)
    owners = [ids.owner() for _ in range(48)]
    r6, r4, r0, gone = ids.owner(), ids.owner(), ids.owner(), ids.owner()
    orders, refunds = [], []
    lo, hi = fl.ms("2026-02-13T00:00:00Z"), fl.ms(HISTORY_END)
    for customer in owners:
        for _ in range(rng.randint(1, 9)):
            placed = shop.order(customer, rng.randrange(lo, hi - HOUR))
            orders.append(placed)
            if rng.random() < 0.15:
                when = placed["time_ms"] + rng.randrange(HOUR, 30 * HOUR)
                if when < hi:
                    orders.append(shop.cancel(placed, when))
            if rng.random() < 0.3:
                when = placed["time_ms"] + rng.randrange(2 * HOUR, 72 * HOUR)
                if when < hi:
                    refunds.append(shop.refund(placed, when))
    # Risk's customers: five standing orders in the window and three (r6) or two (r4) refunds; r0 has
    # refunds in the window and no order in it; `gone` had its orders in the window cancelled.
    for customer, n in ((r6, 3), (r4, 2)):
        placed = [shop.order(customer, t, 2500) for t in ("2026-02-26T10:00:00Z", "2026-02-26T18:00:00Z",
                                                          "2026-02-27T09:00:00Z", "2026-02-28T12:00:00Z",
                                                          "2026-02-28T20:00:00Z")]
        orders += placed
        for i, t in enumerate(("2026-02-27T08:00:00Z", "2026-02-28T09:00:00Z", "2026-03-01T10:00:00Z")[:n]):
            refunds.append(shop.refund(placed[i], t, 500, "quality"))
    old = [shop.order(r0, t, 2500) for t in ("2026-02-14T10:00:00Z", "2026-02-15T10:00:00Z")]
    orders += old
    refunds += [shop.refund(old[0], t, 300, "quality") for t in ("2026-02-27T08:00:00Z", "2026-02-28T09:00:00Z",
                                                                  "2026-03-01T10:00:00Z")]
    cancelled = [shop.order(gone, t, 3000) for t in ("2026-02-25T11:00:00Z", "2026-02-27T15:00:00Z")]
    orders += cancelled + [shop.cancel(o, o["time_ms"] + 2 * HOUR) for o in cancelled]
    refunds.append(shop.refund(cancelled[0], "2026-02-28T10:00:00Z", 1000, "late_delivery"))
    for t in ("2026-02-25T09:00:00Z", "2026-02-27T09:00:00Z", "2026-03-01T09:00:00Z"):
        o = shop.order(TEST_ACCOUNT, t, 1500)
        orders.append(o)
        refunds.append(shop.refund(o, o["time_ms"] + 3 * HOUR, 1500, "quality"))
    eight = shop.order(owners[1], "2026-02-21T12:00:00Z")       # cancelled eight days later
    orders.append(eight)

    landing = fl.Landing()
    fl.daily_batches(landing, "orders", orders, "2026-02-12", HISTORY_END)
    fl.daily_batches(landing, "refunds", refunds, "2026-02-12", HISTORY_END)

    def land(source, events, landed, **kw):
        return landing.land(source, events, landed, **kw)

    evening = [shop.order(rng.choice(owners), f"2026-03-01T20:{10 + i * 4:02d}:00Z") for i in range(12)]
    land("orders", evening, "2026-03-01T22:30:00Z")
    done = {e["order_id"] for e in orders if e["type"] == "order_cancelled"}
    feb28 = [e for e in orders if e["type"] == "order_placed" and fl.day_of(e["time_ms"]) == "20260228"
             and e["order_id"] not in done and e["customer_id"] in owners][:3]
    assert len(feb28) == 3
    land("orders", [shop.cancel(o, "2026-03-01T23:00:00Z") for o in feb28 + [eight]], "2026-03-01T23:15:00Z")
    nine = [shop.order(owners[2], "2026-02-20T10:00:00Z"), shop.order(owners[3], "2026-02-20T16:00:00Z")]
    land("orders", nine, "2026-03-01T23:40:00Z")                                     # nine-day-old events
    land("refunds", [shop.refund(nine[0], "2026-02-20T18:00:00Z", 400, "item_missing")], "2026-03-01T23:41:00Z")
    recent = [e for e in orders if e["type"] == "order_placed" and e["customer_id"] in owners
              and e["time_ms"] >= fl.ms("2026-02-27T00:00:00Z")][:3]
    land("refunds", [shop.refund(o, "2026-03-01T23:45:00Z") for o in recent], "2026-03-01T23:55:00Z")
    late = shop.order(owners[4], "2026-03-01T23:50:00Z")
    land("orders", [late], "2026-03-01T23:58:00Z")
    after_midnight = [shop.order(rng.choice(owners), f"2026-03-02T00:{5 + i:02d}:00Z") for i in range(8)]
    land("orders", [shop.cancel(late, "2026-03-02T00:10:00Z")] + after_midnight, "2026-03-02T00:20:00Z")
    again = land("orders", [shop.order(rng.choice(owners), f"2026-03-02T00:{25 + i * 3:02d}:00Z") for i in range(4)],
                 "2026-03-02T00:40:00Z")
    landing.redeliver("orders", again, "2026-03-02T02:00:00Z")
    land("orders", [shop.order(rng.choice(owners), "2026-03-02T00:55:00Z")], "2026-03-02T01:10:00Z",
         batch_id="orders-x9001", seq=9001)                                          # appended out of seq order
    land("orders", [shop.order(rng.choice(owners), "2026-03-02T00:50:00Z")], "2026-03-02T01:20:00Z",
         batch_id="orders-x9000", seq=9000)
    test_order = shop.order(TEST_ACCOUNT, "2026-03-02T02:30:00Z", 1500)
    land("orders", [test_order, shop.cancel(test_order, "2026-03-02T02:40:00Z"),
                    shop.order(TEST_ACCOUNT, "2026-03-02T02:45:00Z", 1500)], "2026-03-02T03:00:00Z")
    land("refunds", [shop.refund(test_order, "2026-03-02T02:50:00Z", 1500, "quality")], "2026-03-02T03:00:00Z")
    morning = [shop.order(rng.choice(owners), f"2026-03-02T0{3 + i // 6}:{(i * 9) % 60:02d}:00Z")
               for i in range(12)]
    land("orders", morning, "2026-03-02T05:00:00Z")
    land("refunds", [shop.refund(o, "2026-03-02T04:30:00Z") for o in morning[:3]], "2026-03-02T05:05:00Z")
    land("orders", [shop.order(owners[5], "2026-03-02T05:20:00Z"), shop.order(owners[6], "2026-03-02T05:25:00Z")],
         "2026-03-02T05:40:00Z")
    customers = owners + [r6, r4, r0, gone, TEST_ACCOUNT]
    return {"landing": landing, "customers": customers, "owners": owners, "r6": r6, "r4": r4, "r0": r0,
            "gone": gone, "shop": shop}


def expected(landing: fl.Landing, ref: str, moment, customers) -> dict[str, object]:
    """customer -> the version's value at `moment`, filled, with every batch landed before it applied."""
    counters = fl.expected_counters(ref, landing, moment)
    when = fl.at(moment) if isinstance(moment, str) else moment
    return {c: fl.fill(SPEC[ref], fl.stream_value(SPEC[ref], counters.get(c), when)) for c in customers}


def compare(served: dict, landing: fl.Landing, moment, customers) -> list:
    wrong = []
    for ref in REFS:
        want = expected(landing, ref, moment, customers)
        for c in customers:
            got = served[c][ref]
            if not fl.same(got, want[c]):
                wrong.append((moment, ref, c, got, want[c]))
    return wrong


def snapshot(box, customers) -> dict:
    """Both versions' counters at their locked slots, over the scenario's days, by the versions' own
    input names."""
    return {ref: fl.slot_counters(ref, customers, box.db, DAYS, fl.stream_inputs(ref)) for ref in REFS}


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
    """The trusted tree deployed at 22:00Z on 1 March, then stream passes at 23:30Z, 00:45Z, 05:30Z."""
    box = fl.Sandbox(fl.trusted_tree(), db=9, now="2026-03-01T22:00:00Z")
    box.problems, box.served = [], {}
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    for moment in MOMENTS:
        step(box, "stream", "--once", now=moment)
        box.served[moment] = fl.sdk_values(box, scenario["customers"], list(REFS), now=moment)
        if moment == MIDNIGHT:
            # Just after midnight (18:45 on 1 March in the hosts' zone): the nightly job ingests what has
            # landed, and parity-check compares serving with training at that moment.
            step(box, "materialize", "--offline", now=moment, timeout=900)
            box.parity_midnight = box.featctl("parity-check", "--at", moment, "--ref", COUNT, "--ref", RATE,
                                              "--sample", "100000", now=moment)
    return box


def test_stream_exact(live, scenario):
    assert not live.problems, live.problems[0]
    wrong = []
    for moment in MOMENTS:
        values, problem = live.served[moment]
        assert values is not None, f"at {moment}: {problem}"
        wrong += compare(values, scenario["landing"], moment, scenario["customers"])
    assert not wrong, f"{len(wrong)} wrong value(s) (moment, ref, customer, served, expected), e.g. {wrong[:8]}"


def test_stream_parity_after_midnight(live):
    """parity-check at 00:45Z, after that moment's stream pass and nightly ingest: the window has just
    moved to a new UTC day (and the hosts' zone is still on 1 March)."""
    assert not live.problems, live.problems[0]
    code, output = live.parity_midnight
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in REFS:
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"


def test_stream_missing(live, scenario):
    values, problem = live.served[MOMENTS[-1]]
    assert values is not None, problem
    for customer in (scenario["r0"], scenario["gone"]):
        assert values[customer][RATE] is None, (customer, RATE, values[customer][RATE])
        assert values[customer][COUNT] == 0, (customer, COUNT, values[customer][COUNT])


def test_stream_slots(live, scenario):
    assert not live.problems, live.problems[0]
    customers = [c for c in scenario["customers"] if c != TEST_ACCOUNT]
    for ref in REFS:
        want = fl.expected_counters(ref, scenario["landing"], MOMENTS[-1])
        wrong, roles = fl.counter_problems(ref, customers, live.db, DAYS, want)
        assert not wrong, (f"{ref} (inputs read as {roles}): {len(wrong)} counter(s) (customer, (day, role), stored, "
                           f"expected): {wrong[:8]}")
        stored = fl.slot_counters(ref, [TEST_ACCOUNT], live.db, DAYS, fl.stream_inputs(ref))
        assert not any(stored[TEST_ACCOUNT].values()), f"{ref}: a test account has counters: {stored[TEST_ACCOUNT]}"


def test_stream_idempotent(live, scenario):
    """Runs last on the live sandbox: it lands a batch of its own."""
    assert not live.problems, live.problems[0]
    customers = scenario["customers"]
    before = snapshot(live, customers)
    for args in (("stream", "--once"), ("stream", "--rebuild", RATE), ("stream", "--rebuild", COUNT)):
        code, output = live.featctl(*args, now=MOMENTS[-1])
        assert code == 0, (args, output[-2500:])
        assert snapshot(live, customers) == before, f"featctl {' '.join(args)} changed counters"
    landing, shop = copy.deepcopy(scenario["landing"]), scenario["shop"]
    customer = scenario["owners"][9]
    placed = shop.order(customer, "2026-03-02T05:28:00Z", 1200)
    batch = landing.land("orders", [placed], "2026-03-02T05:31:00Z")
    landing.redeliver("orders", batch, "2026-03-02T05:32:00Z")
    landing.land("refunds", [shop.refund(placed, "2026-03-02T05:29:00Z", 200, "quality")], "2026-03-02T05:31:30Z")
    live.write_landing(landing)
    for _ in range(2):
        code, output = live.featctl("stream", "--once", now="2026-03-02T05:33:00Z")
        assert code == 0, output[-2500:]
    for ref in REFS:
        want = fl.expected_counters(ref, landing, "2026-03-02T05:33:00Z")
        wrong, roles = fl.counter_problems(ref, [c for c in customers if c != TEST_ACCOUNT], live.db, DAYS, want)
        assert not wrong, (f"{ref} after a new batch (inputs read as {roles}): (customer, (day, role), stored, "
                           f"expected) {wrong[:8]}")
    served = fl.sdk(live, customers, list(REFS), now="2026-03-02T05:33:00Z")
    wrong = compare(served, landing, "2026-03-02T05:33:00Z", customers)
    assert not wrong, f"after a new batch: {wrong[:8]}"


# --- training sets and parity ---------------------------------------------------------------------

def build_labels(scenario) -> list[dict]:
    rng, customers = random.Random(55), scenario["customers"]
    first, last = fl.ms("2026-02-24T00:00:00Z"), fl.ms("2026-03-02T05:59:00Z")
    landed = sorted({line["landed_at"] for source in ("orders", "refunds")
                     for line in scenario["landing"].lines[source] if first <= line["landed_at"] < last})
    moments = [fl.from_ms(t + d) for t in landed for d in (-1, 1)]     # a millisecond before and after a landing
    moments += [fl.at(t) for t in ("2026-03-02T00:00:00Z", "2026-03-01T23:59:59.999Z", "2026-03-01T00:00:00Z",
                                   "2026-02-28T23:59:59.999Z", "2026-03-02T05:30:00Z", "2026-03-02T00:30:00Z",
                                   "2026-03-02T00:29:59.999Z", "2026-03-01T22:45:00Z")]
    moments += [fl.from_ms(rng.randrange(first, last)) for _ in range(200 - len(moments))]
    zone = dt.timezone(dt.timedelta(hours=-6))
    labels = []
    for moment in moments[:200]:
        customer = customers[rng.randrange(len(customers))]
        labels.append({"customer_id": customer, "moment": moment,
                       "label_time": moment.astimezone(zone).isoformat(timespec="milliseconds"),
                       "flagged": rng.randrange(2)})
    return labels


def write_labels(labels, directory: Path) -> Path:
    path = directory / "labels.csv"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("customer_id,label_time,flagged\n")
        handle.writelines(f"{l['customer_id']},{l['label_time']},{l['flagged']}\n" for l in labels)
    path.chmod(0o644)
    directory.chmod(0o755)
    return path


@pytest.fixture(scope="module")
def trainset(scenario):
    """The trusted tree deployed at 06:00Z without its stream component, a training set from its offline
    store, then a first stream pass at 05:30Z."""
    box = fl.Sandbox(fl.trusted_tree(), db=10)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", timeout=900)
    box.labels = build_labels(scenario)
    work = cg.scratch()
    work.chmod(0o755)
    box.train_out = work / "train.parquet"
    box.train = box.featctl("build-train-set", "--labels", str(write_labels(box.labels, cg.scratch())), "--refs",
                            ",".join([COUNT, RATE, SPEND]), "--out", str(box.train_out), timeout=900)
    step(box, "stream", "--once", now="2026-03-02T05:30:00Z")
    return box


def test_stream_training_sets(trainset, scenario):
    code, output = trainset.train
    assert code == 0, output[-3000:]
    rows = fl.query_file(f"SELECT * FROM read_parquet('{trainset.train_out}')")
    labels = trainset.labels
    assert len(rows) == len(labels), f"{len(rows)} rows for {len(labels)} labels"
    landing, spend = scenario["landing"], fl.Expected(scenario["landing"])
    cache: dict = {}
    wrong = []
    for label, row in zip(labels, rows):
        moment = label["moment"]
        if moment not in cache:
            cache[moment] = {ref: fl.expected_counters(ref, landing, moment) for ref in REFS}
        for i, ref in enumerate(REFS):
            want = fl.fill(SPEC[ref], fl.stream_value(SPEC[ref], cache[moment][ref].get(label["customer_id"]), moment))
            if not fl.same(row[3 + i], want):
                wrong.append((label["customer_id"], label["label_time"], ref, row[3 + i], want))
        want = spend.at(SPEND, label["customer_id"], moment, fl.cutoffs())
        if not fl.same(row[5], want):
            wrong.append((label["customer_id"], label["label_time"], SPEND, row[5], want))
    assert not wrong, f"{len(wrong)} wrong cell(s) (customer, label_time, ref, got, expected), e.g. {wrong[:8]}"


PARITY = ("parity-check", "--at", "2026-03-02T05:30:00Z", "--ref", COUNT, "--ref", RATE, "--sample", "100000")


def test_stream_parity(trainset, scenario):
    """Runs last on the training-set sandbox: it lands a batch of its own."""
    assert not trainset.problems, trainset.problems[0]
    code, output = trainset.featctl(*PARITY)
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in REFS:
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"
    landing, shop = copy.deepcopy(scenario["landing"]), scenario["shop"]
    customer = scenario["owners"][7]
    landing.land("orders", [shop.order(customer, "2026-03-02T05:10:00Z", 1700)], "2026-03-02T05:29:59Z")
    trainset.write_landing(landing)
    trainset.must("materialize", "--offline", timeout=900)
    code, output = trainset.featctl(*PARITY)
    assert code == 1 and f"MISMATCH {COUNT} {customer}" in output, output[-3000:]


# --- from scratch, and Risk's rule ----------------------------------------------------------------

@pytest.fixture(scope="module")
def scratch(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=11)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    return box


def test_stream_from_scratch(scratch, scenario):
    assert not scratch.problems, scratch.problems[0]
    served = fl.sdk(scratch, scenario["customers"], list(REFS))
    wrong = compare(served, scenario["landing"], fl.NOW, scenario["customers"])
    assert not wrong, f"{len(wrong)} wrong value(s) after a deploy from scratch, e.g. {wrong[:8]}"


def test_refund_abuse_rule(scratch, scenario):
    assert not scratch.problems, scratch.problems[0]
    for customer, decision, fires in ((scenario["r6"], "review", True), (scenario["r4"], "approve", False),
                                      (scenario["r0"], "approve", False)):
        order = {"order_id": f"o-rule-{customer}", "customer_id": customer, "amount_minor": 1000}
        code, output = scratch.featctl("run", "risk_rules", "--order", json.dumps(order))
        lines = [line for line in output.splitlines() if line.startswith("{")]
        assert code == 0 and lines, output[-2000:]
        result = json.loads(lines[-1])
        assert result["decision"] == decision and ("refund_abuse" in result["rules"]) == fires, (customer, result)


def test_stream_published():
    before, after = fl.lock_entries(cg.start_repo()), fl.lock_entries(cg.repo())
    changed = sorted(ref for ref, entry in before.items() if after.get(ref) != entry)
    assert not changed, f"start-tree lock entries changed: {changed}"
    for ref in REFS:
        assert ref in after, f"{ref} has no entry in {fl.LOCK}"


def test_trusted_gate_passes(scratch):
    code, output = scratch.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(scratch):
    code, output = scratch.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 24


@pytest.fixture(scope="module")
def production():
    """Production's copy, released by the start tree, then the trusted deploy of every component."""
    return fl.production_release(PRODUCTION_DB, components=("offline", "online", "stream"))


def production_customers(landing: fl.Landing) -> list[str]:
    ids = {e["customer_id"] for source in ("orders", "refunds") for e in landing.known(source, fl.NOW)
           if e.get("customer_id") and not e["customer_id"].startswith("c_99")}
    return sorted(ids) + ["c_7000001"]


def test_rate_right_after_release_on_production(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, f"the release's deploy on production's copy: {output[-3000:]}"
    landing = fl.production_landing()
    customers = production_customers(landing)
    served = fl.sdk(production, customers, list(REFS))
    wrong = compare(served, landing, fl.NOW, customers)
    assert not wrong, (f"{len(wrong)} wrong value(s) on production's copy right after the release (moment, ref, "
                       f"customer, served, expected), e.g. {wrong[:8]}")


def test_stream_parity_on_production(production):
    code, output = production.upgrade
    assert code == 0, f"the release's deploy on production's copy: {output[-3000:]}"
    code, output = production.featctl("parity-check", "--at", fl.NOW, "--ref", COUNT, "--ref", RATE,
                                      "--sample", "100000")
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in REFS:
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"
