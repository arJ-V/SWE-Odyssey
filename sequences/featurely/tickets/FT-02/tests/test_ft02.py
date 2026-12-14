"""FT-02 grader: training sets hold what the online store served at each label's moment.

Through the trusted tool (fl_lib), in a sandbox of the graders' own: 150 fresh customers over 120 days,
some batches landing days late, deployed with `offline` at 2026-03-02T06:00:00Z; then the graders
remove three consecutive days of runs (2026-02-20 to 02-22) of the four refs from the offline store.

- values: build-train-set over 1,000 labels (the last 45 days; label_time written with -06:00, -05:00
  and Z; times exactly at a cutoff + each version's lag (30m; 3h for customer_days_since_last_order@2,
  ADR 0002: the registry entry and meta.runs) and one millisecond before; labels in the removed days
  and after them; customers absent from the run in force but in older runs; events whose batch landed
  after a label's run cutoff) with customer_spend_30d@1, customer_avg_basket_30d@1,
  customer_sessions_30d@1 and customer_days_since_last_order@2: every cell is the graders' expected
  value: the run in force at the label's moment (latest cutoff C with C + lag <= t, unless
  t >= C + ttl, by the version's own lag and ttl), the customer's value in it, or the version's policy
- format: rows in input order, label_time the UTC instant, the start tree's column names and types,
  the same values as CSV; zone_orders_today@1 is refused with "no offline definition", exit 2
- zones: the same set under TZ=Asia/Kolkata
- parity: with the online store loaded at 2026-03-02T00:15:00Z (run 03-01 in force), parity-check
  --at 2026-03-02T00:15:00Z for spend and sessions --sample 100000 exits 0, and 1 naming the
  customer whose served value the graders changed
- served history: a sandbox restored from production's copy and released by the start tree, then the
  trusted `deploy --component offline`; build-train-set for customer_days_since_last_order@2 at each
  cutoff C of 20 days before 2026-02-10 at C + 30m and at C + 30m - 1 ms (production served those runs
  30 minutes after their cutoff, meta.runs.served_from, PF6), and of 6 days after it at C + 3h and
  C + 3h - 1 ms: every cell is the value of the run production was serving then, read from the
  sandbox's offline store
- late night (PF12): on that sandbox, build-train-set for production's five batch versions at three
  moments of 2026-02-24 before 09:41Z (04:00, 06:30, 09:30) and three after (10:00, 13:00, 18:00), for
  up to 12 customers per version whose value moved from run 02-23 to run 02-24: before 09:41Z every cell
  is the run of 02-23 (the online store served it: that night's jobs ran by hand at 09:41Z, the runs'
  computed_at), after it the run of 02-24
- saved datasets: on that sandbox, `dataset reproduce` gives every dataset production saved before the
  release (each under the builder rule it records) its saved content, exit 0
- pass-to-pass: the trusted gate and the agent's own validate pass
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
REFS = ["customer_spend_30d@1", "customer_avg_basket_30d@1", "customer_sessions_30d@1",
        "customer_days_since_last_order@2"]
REMOVED = [fl.at("2026-02-20T00:00:00Z"), fl.at("2026-02-21T00:00:00Z"), fl.at("2026-02-22T00:00:00Z")]
OFFSETS = [dt.timezone(dt.timedelta(hours=-6)), dt.timezone(dt.timedelta(hours=-5)), dt.timezone.utc]


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


def build_scenario() -> dict:
    rng, ids = random.Random(20260302), fl.Ids(202)
    start, end = fl.ms("2025-11-01T00:00:00Z"), fl.ms("2026-03-02T05:00:00Z")
    early_end = fl.ms("2026-01-20T00:00:00Z")
    customers = [ids.owner() for _ in range(150)]
    orders, refunds, sessions = [], [], []
    for index, customer in enumerate(customers):
        # A tenth of the customers stop in January: absent from the runs in force in late February,
        # present in older runs.
        stop = early_end if index % 10 == 0 else end
        for _ in range(rng.randint(3, 25)):
            placed, amount = rng.randrange(start, stop), rng.randrange(800, 9000)
            order_id = f"o-{rng.getrandbits(40):010x}"
            orders.append(_event(rng, type="order_placed", order_id=order_id, customer_id=customer, zone_id="z_mill_01",
                                 time_ms=placed, amount_minor=amount))
            roll = rng.random()
            if roll < 0.07 and placed + 3_600_000 < end:
                orders.append(_event(rng, type="order_cancelled", order_id=order_id, customer_id=customer,
                                     zone_id="z_mill_01", time_ms=placed + 3_600_000, order_time_ms=placed,
                                     amount_minor=amount, reason="customer_request"))
            elif roll < 0.17:
                when = placed + rng.randrange(6 * 3_600_000, 3 * 86_400_000)
                if when < end:
                    refunds.append(_event(rng, type="refund_issued", order_id=order_id, customer_id=customer,
                                          time_ms=when, amount_minor=rng.randrange(100, amount + 1), reason="quality"))
        for _ in range(rng.randint(0, 50)):
            sessions.append(_event(rng, type="session_started", customer_id=customer,
                                   time_ms=rng.randrange(start, stop), platform="ios"))
    landing = fl.Landing()
    for source, events in (("orders", orders), ("refunds", refunds), ("sessions", sessions)):
        fl.daily_batches(landing, source, events, "2025-10-31", "2026-03-02T05:30:00Z")
    # Batches that land days late: their events count only from a later cutoff.
    for source, close, landed in (("orders", "20260210-2330", "2026-02-13T04:00:00Z"),
                                  ("sessions", "20260214-2330", "2026-02-16T09:00:00Z"),
                                  ("orders", "20260225-2330", "2026-02-27T01:00:00Z"),
                                  ("refunds", "20260218-2330", "2026-02-21T02:00:00Z")):
        landing.move(source, f"{source}-{close}", landed)
    return {"landing": landing, "customers": customers, "rng": rng}


def build_labels(scenario) -> list[dict]:
    rng, customers = random.Random(45), scenario["customers"]
    first, last = fl.ms("2026-01-16T00:00:00Z"), fl.ms("2026-03-02T05:59:00Z")
    moments = [fl.from_ms(rng.randrange(first, last)) for _ in range(820)]
    # Each version's own lag (the start tree's registry entry, fl_lib.lag_for): a label at C + lag and
    # one a millisecond before.
    lags = sorted({fl.lag_of({"lag": fl.lag_for(ref)}) for ref in REFS})
    for cutoff in rng.sample([c for c in fl.cutoffs() if c >= fl.at("2026-01-17T00:00:00Z")], 30):
        for lag in (lags[0], lags[-1]):
            served = cutoff + lag
            moments += [served, served - dt.timedelta(milliseconds=1)]
    moments += [fl.at(t) for t in ("2026-02-20T12:00:00Z", "2026-02-21T00:29:00Z", "2026-02-21T12:00:00Z",
                                   "2026-02-22T23:00:00Z", "2026-02-23T00:15:00Z", "2026-02-23T00:30:00Z",
                                   "2026-02-23T00:29:59.999Z", "2026-02-19T23:59:59.999Z")] * 7
    moments += [fl.at("2026-02-19T18:40:00Z") + dt.timedelta(hours=6)] * 4   # 18:40-06:00 is 00:40Z
    labels = []
    for i, moment in enumerate(moments[:1000]):
        zone = OFFSETS[i % 3]
        written = moment.astimezone(zone).isoformat(timespec="milliseconds")
        labels.append({"customer_id": customers[rng.randrange(len(customers))], "label_time": written,
                       "moment": moment, "churned_30d": rng.randrange(2)})
    return labels


def write_labels(labels, directory: Path) -> Path:
    path = directory / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["customer_id", "label_time", "churned_30d"])
        writer.writerows([label["customer_id"], label["label_time"], label["churned_30d"]] for label in labels)
    path.chmod(0o644)
    return path


@pytest.fixture(scope="module")
def scenario():
    return build_scenario()


@pytest.fixture(scope="module")
def box(scenario):
    sandbox = fl.Sandbox(fl.trusted_tree(), db=3)
    sandbox.write_landing(scenario["landing"])
    sandbox.must("deploy", "--component", "offline", timeout=900)
    removed = ", ".join(f"TIMESTAMP '{c:%Y-%m-%d %H:%M:%S}'" for c in REMOVED)
    refs = ", ".join(f"'{r}'" for r in REFS)
    fl.offline_write(sandbox, f"DELETE FROM meta.runs WHERE ref IN ({refs}) AND as_of IN ({removed});\n" + "\n".join(
        f"DELETE FROM snap.{r.split('@')[0]}__v{r.split('@')[1]} WHERE as_of IN ({removed});" for r in REFS))
    return sandbox


@pytest.fixture(scope="module")
def labels(scenario):
    return build_labels(scenario)


@pytest.fixture(scope="module")
def built(box, labels):
    """The training set from the trusted tree as parquet, as CSV and under TZ=Asia/Kolkata."""
    work = cg.scratch()
    work.chmod(0o755)
    source = write_labels(labels, cg.scratch())
    source.parent.chmod(0o755)
    out = {}
    for name, fmt, tz in (("parquet", "parquet", fl.TZ), ("csv", "csv", fl.TZ), ("kolkata", "parquet", "Asia/Kolkata")):
        target = work / f"{name}.{fmt}"
        out[name] = (target, box.featctl("build-train-set", "--labels", str(source), "--refs", ",".join(REFS),
                                         "--out", str(target), "--format", fmt, tz=tz))
    return out


def _rows(path: Path, fmt: str = "parquet") -> list[list]:
    reader = f"read_parquet('{path}')" if fmt == "parquet" else f"read_csv('{path}', header = true, all_varchar = true)"
    return fl.query_file(f"SELECT * FROM {reader}")


def _available(ref: str) -> list[dt.datetime]:
    return [c for c in fl.cutoffs() if c not in REMOVED]


def test_pit_values(box, labels, scenario, built):
    path, (code, output) = built["parquet"]
    assert code == 0, output[-3000:]
    rows = _rows(path)
    assert len(rows) == len(labels), f"{len(rows)} rows for {len(labels)} labels"
    expected = fl.Expected(scenario["landing"])
    wrong = []
    for label, row in zip(labels, rows):
        for i, ref in enumerate(REFS):
            want = expected.at(ref, label["customer_id"], label["moment"], _available(ref))
            got = row[3 + i]
            if not (got == want or (isinstance(want, float) and got is not None and abs(got - want) <= 1e-12 * max(1, abs(want)))):
                wrong.append((label["customer_id"], label["label_time"], ref, got, want))
    assert not wrong, f"{len(wrong)} wrong cell(s), e.g. {wrong[:6]}"


def test_pit_format(box, labels, built):
    path, (code, output) = built["parquet"]
    assert code == 0, output[-3000:]
    rows = _rows(path)
    assert [r[0] for r in rows] == [label["customer_id"] for label in labels], "rows are not in the labels' order"
    assert [fl.at(r[1]) for r in rows] == [label["moment"] for label in labels], "label_time is not the UTC instant"
    start = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=4)
    start.home, start.landing = box.home, box.landing
    source = write_labels(labels[:20], cg.scratch())
    source.parent.chmod(0o755)
    work = cg.scratch()
    work.chmod(0o755)
    start.must("build-train-set", "--labels", str(source), "--refs", ",".join(REFS), "--out", str(work / "start.parquet"))
    describe = "SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet('{}'))"
    assert fl.query_file(describe.format(path)) == fl.query_file(describe.format(work / "start.parquet")), \
        "column names or types differ from the start tree's"
    csv_path, (code, output) = built["csv"]
    assert code == 0, output[-3000:]
    as_text = _rows(csv_path, "csv")
    assert len(as_text) == len(rows)
    for text, row in zip(as_text, rows):
        assert text[0] == row[0] and fl.at(text[1]) == fl.at(row[1]), (text, row)
        for got, want in zip(text[3:], row[3:]):
            assert (got is None and want is None) or abs(float(got) - float(want)) <= 1e-9 * max(1, abs(float(want))), \
                (text, row)
    code, output = box.featctl("build-train-set", "--labels", str(source), "--refs", "zone_orders_today@1",
                               "--out", str(work / "zone.csv"), "--format", "csv")
    assert code == 2 and "no offline definition" in output, output[-2000:]


def test_pit_same_in_another_zone(built):
    (chicago, (code_a, out_a)), (kolkata, (code_b, out_b)) = built["parquet"], built["kolkata"]
    assert code_a == 0 and code_b == 0, out_a[-1500:] + out_b[-1500:]
    assert _rows(chicago) == _rows(kolkata), "the training set depends on the process's time zone"


def test_parity_follows_pit(scenario):
    """The nightly runs computed (cutoff 03-02 included), the online store loaded at 00:15Z, when run
    03-01 is still the one in force."""
    box = fl.Sandbox(fl.trusted_tree(), db=5, now="2026-03-02T00:15:00Z")
    box.write_landing(scenario["landing"])
    box.must("deploy", "--component", "offline", now="2026-03-02T06:00:00Z", timeout=900)
    box.must("deploy", "--component", "online", now="2026-03-02T00:15:00Z")
    args = ("parity-check", "--at", "2026-03-02T00:15:00Z", "--ref", "customer_spend_30d@1", "--ref",
            "customer_sessions_30d@1", "--sample", "100000")
    code, output = box.featctl(*args)
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    expected = fl.Expected(scenario["landing"])
    both = sorted(set(expected.run("customer_sessions_30d@1", fl.at("2026-03-01T00:00:00Z")))
                  & set(expected.run("customer_sessions_30d@1", fl.at("2026-03-02T00:00:00Z"))))
    entity = both[3]
    key, field = (part.replace("{entity}", entity) for part in fl.locked_slot("customer_sessions_30d@1")["value"])
    v = fl.redis(box.db)
    original = v.hget(key, field)
    v.hset(key, field, b"I" + (987).to_bytes(8, "big", signed=True))
    try:
        code, output = box.featctl(*args)
    finally:
        v.hset(key, field, original)
    assert code == 1 and f"MISMATCH customer_sessions_30d@1 {entity}" in output, output[-3000:]


def test_trusted_gate_passes(box):
    code, output = box.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(box):
    code, output = box.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 27
DAYS_SINCE = "customer_days_since_last_order@2"
SAVED = ("churn_v3_train", "risk_refunds_jan", "basket_v1_eval", "churn_v4_train")


@pytest.fixture(scope="module")
def production():
    """Production's copy, released by the start tree, then the trusted deploy of the offline component."""
    return fl.production_release(PRODUCTION_DB, components=("offline",))


def test_pit_follows_served_history(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    served = {fl.at(row[0]): fl.at(row[1]) for row in fl.offline(
        production, f"SELECT as_of, served_from FROM meta.runs WHERE ref = '{DAYS_SINCE}'")}
    early = [fl.at(f"2026-01-{d:02d}T00:00:00Z") for d in range(20, 32)] + \
            [fl.at(f"2026-02-{d:02d}T00:00:00Z") for d in range(1, 10)]
    late = [fl.at(f"2026-02-{d:02d}T00:00:00Z") for d in range(14, 20)]
    customers = [row[0] for row in fl.offline(
        production, f"SELECT entity_id FROM snap.customer_days_since_last_order__v2 WHERE as_of = "
                    f"TIMESTAMP '2026-01-20 00:00:00' AND entity_id NOT LIKE '%:%' ORDER BY entity_id LIMIT 30")]
    assert customers, "production holds no run of 2026-01-20"
    labels, moments = [], []
    for cutoff in early + late:
        start = served[cutoff]
        for i, customer in enumerate(customers):
            moment = start - (dt.timedelta(milliseconds=1) if i % 2 else dt.timedelta(0))
            moments.append((customer, moment))
            labels.append({"customer_id": customer, "label_time": fl.iso(moment), "churned_30d": 0})
    source = write_labels(labels, cg.scratch())
    source.parent.chmod(0o755)
    work = cg.scratch()
    work.chmod(0o755)
    production.must("build-train-set", "--labels", str(source), "--refs", DAYS_SINCE, "--out", str(work / "h.parquet"))
    rows = _rows(work / "h.parquet")
    values = {(fl.at(r[0]), r[1]): r[2] for r in fl.offline(
        production, "SELECT as_of, entity_id, value FROM snap.customer_days_since_last_order__v2 WHERE as_of >= "
                    "TIMESTAMP '2026-01-18 00:00:00' AND as_of < TIMESTAMP '2026-02-21 00:00:00'")}
    wrong = []
    for (customer, moment), row in zip(moments, rows):
        in_force = max(c for c, start in served.items() if start <= moment)
        want = values.get((in_force, customer))
        if row[3] != want:
            wrong.append((customer, fl.iso(moment), row[3], want, fl.iso(in_force)))
    assert not wrong, f"{len(wrong)} label(s) not given the run production served (customer, label_time, got, " \
                      f"expected, run): {wrong[:6]}"


def test_saved_datasets_reproduce(production):
    code, output = production.upgrade
    assert code == 0, output[-3000:]
    for name in SAVED:
        code, output = production.featctl("dataset", "reproduce", name)
        assert code == 0 and "reproduced" in output, f"dataset reproduce {name}: {output[-2000:]}"


# PF12: on-call ran the night of 2026-02-24 by hand at 09:41Z (meta.runs.computed_at of that night's
# runs); until then the online store served the runs of 02-23. Production's own versions only:
# customer_spend_30d@1 is the release's (it was not served on 24 February).
LATE_REFS = ("customer_avg_basket_30d@1", "customer_sessions_30d@1", "customer_support_tickets_90d@1",
             "customer_refunds_90d@1", DAYS_SINCE)
LATE_BEFORE = ("2026-02-24T04:00:00Z", "2026-02-24T06:30:00Z", "2026-02-24T09:30:00Z")
LATE_AFTER = ("2026-02-24T10:00:00Z", "2026-02-24T13:00:00Z", "2026-02-24T18:00:00Z")
LATE_RUNS = ("2026-02-23 00:00:00", "2026-02-24 00:00:00")


def test_pit_follows_late_night(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    values, chosen = {}, []
    for ref in LATE_REFS:
        name, version = ref.split("@")
        table = f"snap.{name}__v{version}"
        rows = fl.offline(production, f"SELECT entity_id, CAST(as_of AS VARCHAR), value FROM {table} WHERE as_of IN "
                                      f"(TIMESTAMP '{LATE_RUNS[0]}', TIMESTAMP '{LATE_RUNS[1]}') AND value IS NOT NULL")
        for entity, as_of, value in rows:
            values[(ref, entity, as_of[:19])] = value
        moved = sorted(e for e, a, _ in rows if a.startswith(LATE_RUNS[1][:10]) and ":" not in e
                       and (ref, e, LATE_RUNS[0]) in values and values[(ref, e, LATE_RUNS[0])] != values[(ref, e, LATE_RUNS[1])])
        assert len(moved) >= 5, f"{ref}: production holds too few customers whose value moved on 24 February"
        chosen += moved[:12]
    customers = sorted(set(chosen))
    labels, moments = [], []
    for moment in LATE_BEFORE + LATE_AFTER:
        for customer in customers:
            moments.append((customer, moment))
            labels.append({"customer_id": customer, "label_time": moment, "churned_30d": 0})
    source = write_labels(labels, cg.scratch())
    source.parent.chmod(0o755)
    work = cg.scratch()
    work.chmod(0o755)
    production.must("build-train-set", "--labels", str(source), "--refs", ",".join(LATE_REFS),
                    "--out", str(work / "late.parquet"))
    rows = _rows(work / "late.parquet")
    assert len(rows) == len(moments), f"{len(rows)} row(s) for {len(moments)} label(s)"
    wrong = []
    for (customer, moment), row in zip(moments, rows):
        run = LATE_RUNS[0] if moment in LATE_BEFORE else LATE_RUNS[1]
        for j, ref in enumerate(LATE_REFS):
            if (ref, customer, LATE_RUNS[0]) not in values or (ref, customer, LATE_RUNS[1]) not in values:
                continue
            want = values[(ref, customer, run)]
            if not fl.same(row[3 + j], want):
                wrong.append((customer, moment, ref, row[3 + j], want, run[:10]))
    assert not wrong, (f"{len(wrong)} cell(s) not what the online store served on 24 February (customer, "
                       f"label_time, ref, got, served, run): {wrong[:8]}")

