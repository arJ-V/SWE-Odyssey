"""FT-06 grader: serving matches training for every online batch version, at any moment, including
after a night whose jobs did not run; parity-check catches a value served for an entity its run lacks.

Through the trusted tool (fl_lib), with the graders' landing area: fresh account owners (plain ids,
SEQUENCE.md "Planted defects versus earlier checks") who are active;
whose last activity left a 30-day or a 90-day window between yesterday's cutoff and today's (in
yesterday's run, absent from today's); inactive for ten days; seen only months ago; never seen.

- serving: the trusted tree's runs computed at 06:00Z on 2 March, the online store materialized after
  each of the last 12 cutoffs in turn (at C + 3h, the latest lag of the versions); at 06:00Z, for every customer and online batch
  version, the SDK's value equals the training set's value for a label at 06:00Z and the graders'
  expected value (ADR 0002's serving rule)
- night: runs up to cutoff 1 March for every version but customer_support_tickets_90d@1, whose runs
  stop at 28 February; the online store materialized after each cutoff, the last time at 1 March
  03:00Z; no job on 2 March (ADR 0002: each version has its own runs, a night's jobs may fail for one
  or for all, and a run is never served at or after C + ttl). At 1 March 12:00Z support still serves its run of 28 February (in force
  until 2 March 00:00Z) and the others their run of 1 March; at 2 March 06:00Z support is missing (0)
  for every customer, through the SDK and in a training set, and every other version is current
- slots: in both, what a direct reader gets from the slot of each version's latest lock record at
  the last materialization (fl_lib.batch_slot_read: placeholders other than {entity} bound from the
  store, the run in force among the cutoffs it offers) is the value of the run in force and that
  run's as-of; for an entity absent from the run, a missing value, with no cutoff or that run's
  (fl_lib.slot_holds; ADR 0002: absent and NULL are both missing; ADR 0001: a cutoff's key may name
  no entity)
- upgrade: a sandbox built nightly by the start tree for 12 days, then the trusted deploy of the
  grading copy (offline, online): nothing is refused, the SDK's values are the expected ones and the
  slots hold them
- scores: `run churn_scorer --date 2026-03-02` gives, for the accounts the store holds (plain owners
  here, no member profiles), the scores of the expected values through the start tree's model and the
  scorer's transforms
- parity (last): `parity-check --at 06:00Z --sample 100000` exits 0; after the graders delete one
  customer's row from run 2 March of snap.customer_sessions_30d__v1, it exits 1 naming that customer
- production (db 31): production's copy released by the start tree, then the grading copy's deploy
  (offline, online); a training set at 06:00Z of every customer the landing area names, built by the
  start tree's builder (the training sets are the truth). Serving: the SDK gives every customer and
  online batch version what the training set holds (the start tree's SDK did not, for some: checked).
  Scores: every scored owner whose plan has member profiles (the graders' own accounts directory,
  fl.accounts_directory) is scored by churn v4 on the owner's own training row, the members' values
  not added in (production has such owners whose members' sessions or refunds are not 0: checked)
- streaming undisturbed (pass-to-pass): after the upgrade, `stream --once` at 00:45Z and 05:30Z gives
  FT-05's versions their expected values
- lock (pass-to-pass): start-tree lock entries unchanged but for appended amendments
- pass-to-pass: the trusted gate and the agent's own validate pass

Fixtures never fail: they record what went wrong, and the tests report it.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
BATCH_REFS = ["customer_avg_basket_30d@1", "customer_days_since_last_order@2", "customer_refunds_90d@1",
              "customer_sessions_30d@1", "customer_spend_30d@1", "customer_support_tickets_90d@1"]
SUPPORT, SESSIONS = "customer_support_tickets_90d@1", "customer_sessions_30d@1"
STREAM_REFS = ["customer_orders_7d@1", "customer_refund_rate_7d@1"]
STREAM_MOMENTS = ("2026-03-02T00:45:00Z", "2026-03-02T05:30:00Z")
D, D1 = fl.at("2026-03-02T00:00:00Z"), fl.at("2026-03-01T00:00:00Z")
D1_NOON, D_MORNING = "2026-03-01T12:00:00Z", fl.NOW
LAST12 = [D - fl.DAY * i for i in reversed(range(12))]          # 19 February .. 2 March
NIGHT12 = [c - fl.DAY for c in LAST12]                          # 18 February .. 1 March
HOUR = 3_600_000
ZONES = ("z_harbor_01", "z_market_01", "z_mill_02")
REASONS = ("item_missing", "quality", "late_delivery", "courier_damage")


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


def build_scenario() -> dict:
    rng, ids = random.Random(20260306), fl.Ids(606)
    orders, refunds, sessions, support = [], [], [], []

    def order(customer, when, amount=None, cancel_after=None, refund_after=None):
        placed = _event(rng, type="order_placed", order_id=f"o-{rng.getrandbits(40):010x}", customer_id=customer,
                        zone_id=rng.choice(ZONES), time_ms=fl.ms(when), amount_minor=amount or rng.randrange(700, 12000))
        orders.append(placed)
        if cancel_after is not None:
            orders.append(_event(rng, type="order_cancelled", order_id=placed["order_id"], customer_id=customer,
                                 zone_id=placed["zone_id"], time_ms=placed["time_ms"] + cancel_after,
                                 order_time_ms=placed["time_ms"], amount_minor=placed["amount_minor"],
                                 reason="customer_request"))
        if refund_after is not None:
            refunds.append(_event(rng, type="refund_issued", order_id=placed["order_id"], customer_id=customer,
                                  time_ms=placed["time_ms"] + refund_after,
                                  amount_minor=max(100, placed["amount_minor"] // 2), reason=rng.choice(REASONS)))
        return placed

    def session(customer, when):
        sessions.append(_event(rng, type="session_started", customer_id=customer, time_ms=fl.ms(when), platform="ios"))

    def ticket(customer, when):
        support.append(_event(rng, type="ticket_opened", customer_id=customer, time_ms=fl.ms(when), topic="late_delivery"))

    def activity(customer, lo, hi, n_orders, n_sessions, n_tickets):
        lo, hi = fl.ms(lo), fl.ms(hi)
        for _ in range(n_orders):
            when = rng.randrange(lo, hi - 3 * HOUR)
            order(customer, when, cancel_after=HOUR if rng.random() < 0.1 else None,
                  refund_after=rng.randrange(HOUR, 2 * HOUR) if rng.random() < 0.25 else None)
        for _ in range(n_sessions):
            session(customer, rng.randrange(lo, hi))
        for _ in range(n_tickets):
            ticket(customer, rng.randrange(lo, hi))

    end = "2026-03-02T05:00:00Z"
    active = [ids.owner() for _ in range(30)]
    for customer in active:
        activity(customer, "2025-11-20T00:00:00Z", end, rng.randint(3, 14), rng.randint(5, 40), rng.randint(0, 3))
    # In yesterday's run, absent from today's: their last activity left a 30-day (or 90-day) window
    # between cutoff 1 March and cutoff 2 March.
    left30 = [ids.owner() for _ in range(8)]
    for i, customer in enumerate(left30):
        order(customer, f"2026-01-30T{8 + i:02d}:00:00Z", refund_after=4 * HOUR if i % 2 else None)
        session(customer, f"2026-01-30T{9 + i:02d}:30:00Z")
    left90 = [ids.owner() for _ in range(6)]
    for i, customer in enumerate(left90):
        placed = order(customer, f"2025-11-25T{10 + i:02d}:00:00Z")
        refunds.append(_event(rng, type="refund_issued", order_id=placed["order_id"], customer_id=customer,
                              time_ms=fl.ms(f"2025-12-01T{10 + i:02d}:00:00Z"), amount_minor=500, reason="quality"))
        ticket(customer, f"2025-12-01T{11 + i:02d}:00:00Z")
    idle10 = [ids.owner() for _ in range(8)]
    for customer in idle10:
        activity(customer, "2025-12-15T00:00:00Z", "2026-02-20T00:00:00Z", rng.randint(1, 5), rng.randint(1, 8), 1)
    months = [ids.owner() for _ in range(4)]
    for customer in months:
        activity(customer, "2025-11-20T00:00:00Z", "2025-12-20T00:00:00Z", 2, 3, 0)
    never = [ids.owner() for _ in range(4)]
    landing = fl.Landing()
    for source, events in (("orders", orders), ("refunds", refunds), ("sessions", sessions), ("support", support)):
        fl.daily_batches(landing, source, events, "2025-11-19", "2026-03-02T05:30:00Z")
    customers = active + left30 + left90 + idle10 + months + never
    return {"landing": landing, "customers": customers, "active": active}


def step(box, *args, **kwargs) -> tuple[int, str]:
    code, output = box.featctl(*args, **kwargs)
    if code != 0:
        box.problems.append(f"featctl {' '.join(args)} exited {code}: {output[-2500:]}")
    return code, output


def change_offline(box, sql: str) -> None:
    try:
        fl.offline_write(box, sql)
    except pytest.fail.Exception as failure:
        box.problems.append(f"changing the offline store failed: {failure}")


def max_lag():
    """The latest lag of the online batch versions (ADR 0002: each version's own, its registry entry;
    3h for customer_days_since_last_order@2): the online job runs once every version's run is served."""
    specs = fl.registry_versions(cg.start_repo())
    return max(fl.lag_of(specs[ref]) for ref in BATCH_REFS)


def nightly(box, cutoffs) -> None:
    """The online job after each cutoff in turn, at C + the latest lag (max_lag): deploy's online
    component the first time (it records the store's key format), `materialize --online` after that."""
    for i, cutoff in enumerate(cutoffs):
        moment = fl.iso(cutoff + max_lag())
        if i == 0:
            step(box, "deploy", "--component", "online", now=moment, timeout=900)
        else:
            step(box, "materialize", "--online", now=moment, timeout=900)


def labels_file(rows: list[tuple[str, str]]) -> Path:
    directory = cg.scratch()
    directory.chmod(0o755)
    path = directory / "labels.csv"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("customer_id,label_time,flagged\n")
        handle.writelines(f"{customer},{moment},0\n" for customer, moment in rows)
    path.chmod(0o644)
    return path


def training_set(box, rows: list[tuple[str, str]]) -> dict:
    """build-train-set over `rows` (customer, ISO moment) with the six refs: (code, output, path)."""
    work = cg.scratch()
    work.chmod(0o755)
    out = work / "train.parquet"
    code, output = box.featctl("build-train-set", "--labels", str(labels_file(rows)), "--refs", ",".join(BATCH_REFS),
                               "--out", str(out), timeout=900)
    return {"code": code, "output": output, "path": out}


def trained(result: dict) -> list[list]:
    assert result["code"] == 0, result["output"][-3000:]
    return fl.query_file(f"SELECT * FROM read_parquet('{result['path']}')")


def expected_values(scenario, moment, available) -> dict:
    exp = scenario["expected"]
    return {(c, ref): exp.at(ref, c, moment, available[ref]) for c in scenario["customers"] for ref in BATCH_REFS}


def mismatches(values: dict, want: dict, label: str) -> list:
    return [(label, c, ref, values[c][ref], v) for (c, ref), v in want.items() if not fl.same(values[c][ref], v)]


def slot_problems(box, scenario, last_moment, available) -> list:
    """What the slots hold against the run in force at the last materialization."""
    exp, wrong = scenario["expected"], []
    for ref in BATCH_REFS:
        cutoff = fl.in_force(available[ref], last_moment, scenario["specs"][ref].get("ttl", "none"),
                             fl.lag_for(ref))
        run = exp.run(ref, cutoff) if cutoff else {}
        ttl = scenario["specs"][ref].get("ttl", "none")
        for c in scenario["customers"]:
            got = fl.slot_read(ref, c, box.db, at=last_moment, ttl=ttl)
            if not fl.slot_holds(got, c in run, run.get(c), fl.ms(cutoff) if cutoff else None):
                wrong.append((ref, c, got, {"value": run.get(c), "cutoff": fl.ms(cutoff) if c in run else None}))
    return wrong


@pytest.fixture(scope="module")
def scenario():
    out = build_scenario()
    out["expected"] = fl.Expected(out["landing"], tree=cg.start_repo())
    out["specs"] = fl.registry_versions(cg.start_repo())
    return out


ALL = {ref: fl.cutoffs() for ref in BATCH_REFS}                  # runs computed at 06:00Z on 2 March


@pytest.fixture(scope="module")
def serving(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=12)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", timeout=900)
    nightly(box, LAST12)
    box.served = fl.sdk_values(box, scenario["customers"], BATCH_REFS)
    box.train = training_set(box, [(c, fl.NOW) for c in scenario["customers"]])
    return box


def test_serving_matches_training(serving, scenario):
    assert not serving.problems, serving.problems[0]
    values, problem = serving.served
    assert values is not None, problem
    want = expected_values(scenario, fl.NOW, ALL)
    rows = trained(serving.train)
    training = {(row[0], ref): row[3 + i] for row in rows for i, ref in enumerate(BATCH_REFS)}
    wrong = mismatches(values, want, "served")
    wrong += [("trained", c, ref, training.get((c, ref)), v) for (c, ref), v in want.items()
              if not fl.same(training.get((c, ref)), v)]
    assert not wrong, f"{len(wrong)} difference(s) (where, customer, ref, got, expected), e.g. {wrong[:8]}"


NIGHT_ALL = {ref: [c for c in fl.cutoffs("2026-03-01T06:00:00Z") if not (ref == SUPPORT and c == D1)]
             for ref in BATCH_REFS}


@pytest.fixture(scope="module")
def night(scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=13, now="2026-03-01T06:00:00Z")
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", timeout=900)
    change_offline(box, f"DELETE FROM meta.runs WHERE ref = '{SUPPORT}' AND as_of = TIMESTAMP '2026-03-01 00:00:00';\n"
                        "DELETE FROM snap.customer_support_tickets_90d__v1 WHERE as_of = TIMESTAMP '2026-03-01 00:00:00';")
    nightly(box, NIGHT12)
    box.served = {moment: fl.sdk_values(box, scenario["customers"], BATCH_REFS, now=moment)
                  for moment in (D1_NOON, D_MORNING)}
    box.train = training_set(box, [(c, m) for m in (D1_NOON, D_MORNING) for c in scenario["customers"]])
    return box


def test_night_without_jobs(night, scenario):
    assert not night.problems, night.problems[0]
    wrong = []
    for moment in (D1_NOON, D_MORNING):
        values, problem = night.served[moment]
        assert values is not None, f"at {moment}: {problem}"
        wrong += mismatches(values, expected_values(scenario, moment, NIGHT_ALL), moment)
    rows = trained(night.train)
    customers = scenario["customers"]
    for i, row in enumerate(rows):
        moment = (D1_NOON, D_MORNING)[i // len(customers)]
        for j, ref in enumerate(BATCH_REFS):
            want = scenario["expected"].at(ref, row[0], moment, NIGHT_ALL[ref])
            if not fl.same(row[3 + j], want):
                wrong.append((f"trained {moment}", row[0], ref, row[3 + j], want))
    assert not wrong, f"{len(wrong)} difference(s) (where, customer, ref, got, expected), e.g. {wrong[:8]}"


def test_serving_slots(serving, night, scenario):
    assert not serving.problems and not night.problems, (serving.problems + night.problems)[0]
    wrong = slot_problems(serving, scenario, LAST12[-1] + max_lag(), ALL)
    wrong += slot_problems(night, scenario, NIGHT12[-1] + max_lag(), NIGHT_ALL)
    assert not wrong, f"{len(wrong)} slot(s) (ref, customer, stored, expected), e.g. {wrong[:6]}"


@pytest.fixture(scope="module")
def upgrade(scenario):
    """Built nightly by the start tree, then the grading copy deployed over it; then stream passes."""
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=14)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", timeout=900)
    nightly(box, LAST12)
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "offline", "--component", "online", timeout=900)
    box.served = fl.sdk_values(box, scenario["customers"], BATCH_REFS)
    box.streamed = {}
    for moment in STREAM_MOMENTS:
        step(box, "stream", "--once", now=moment)
        box.streamed[moment] = fl.sdk_values(box, scenario["customers"], STREAM_REFS, now=moment)
    return box


def test_upgrade(upgrade, scenario):
    code, output = upgrade.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    values, problem = upgrade.served
    assert values is not None, problem
    wrong = mismatches(values, expected_values(scenario, fl.NOW, ALL), "served")
    wrong += slot_problems(upgrade, scenario, fl.at(fl.NOW), ALL)
    assert not wrong, f"{len(wrong)} difference(s) after the upgrade, e.g. {wrong[:6]}"


def test_scores_follow_training(serving, scenario):
    assert not serving.problems, serving.problems[0]
    code, output = serving.featctl("run", "churn_scorer", "--date", "2026-03-02")
    assert code == 0, output[-3000:]
    path = serving.home / "scores" / "churn" / "20260302.jsonl"
    assert path.is_file(), f"no {path}: {output[-1500:]}"
    got = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    model = json.loads((cg.start_repo() / "models" / "churn_v4.json").read_text(encoding="utf-8"))
    exp = scenario["expected"]
    owners = sorted(c for c in scenario["customers"] if re.fullmatch(r"c_[0-9]{6}", c)
                    and any(c in exp.run(ref, D) for ref in BATCH_REFS))
    want = []
    for c in owners:
        v = {ref: exp.at(ref, c, fl.NOW, ALL[ref]) for ref in BATCH_REFS}
        row = {"avg_basket_usd": float(f"{v['customer_avg_basket_30d@1'] / 100:.2f}"),
               "days_since_last_order": min(int(v["customer_days_since_last_order@2"]), 180),
               "sessions_30d": v[SESSIONS], "has_support_ticket_90d": 1 if v[SUPPORT] > 0 else 0,
               "refunds_90d": v["customer_refunds_90d@1"]}
        z = model["intercept"] + sum(model["coefficients"][name] * float(row[name]) for name in model["inputs"])
        want.append((c, 1.0 / (1.0 + math.exp(-z))))
    assert [line["customer_id"] for line in got] == [c for c, _ in want], "the scored customers differ"
    wrong = [(c, line["score"], s) for line, (c, s) in zip(got, want) if not fl.same(float(line["score"]), s)]
    assert not wrong, f"{len(wrong)} score(s) differ (customer, got, expected), e.g. {wrong[:6]}"


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 31
MODEL_INPUTS = (("avg_basket_usd", "customer_avg_basket_30d@1"),
                ("days_since_last_order", "customer_days_since_last_order@2"), ("sessions_30d", SESSIONS),
                ("has_support_ticket_90d", SUPPORT), ("refunds_90d", "customer_refunds_90d@1"))
PLAN_COUNTS = (SESSIONS, "customer_refunds_90d@1")


def production_customers(landing) -> list[str]:
    """Every customer production's landing area names (a profile, or an owner of the accounts
    source), test accounts left out."""
    out = set()
    for (source, _), events in landing.batches.items():
        for event in events:
            for key in ("customer_id", "owner_id"):
                value = event.get(key)
                if value and not fl._is_test(value):
                    out.add(value)
    return sorted(out)


def churn_score(model: dict, values: dict) -> float:
    """churn v4 of one customer's values (by ref), transformed as the model was trained."""
    v = {name: values[ref] for name, ref in MODEL_INPUTS}
    row = {"avg_basket_usd": float(f"{v['avg_basket_usd'] / 100:.2f}"),
           "days_since_last_order": min(int(v["days_since_last_order"]), 180),
           "sessions_30d": v["sessions_30d"], "has_support_ticket_90d": 1 if v["has_support_ticket_90d"] > 0 else 0,
           "refunds_90d": v["refunds_90d"]}
    z = model["intercept"] + sum(model["coefficients"][name] * float(row[name]) for name in model["inputs"])
    return 1.0 / (1.0 + math.exp(-z))


@pytest.fixture(scope="module")
def production():
    """Production's copy released by the start tree (`deploy --all`); what the start tree's SDK serves
    there; then the grading copy's deploy (offline, online), what its SDK serves, its churn scores of 2
    March, and a training set at 06:00Z for every customer (and every scored owner) built by the start
    tree's builder: the training sets are the truth (the request). Never fails: problems are recorded."""
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=PRODUCTION_DB)
    box.problems, start = [], box.tree
    box.release = box.featctl("deploy", "--all", timeout=900)
    if box.release[0] != 0:
        box.problems.append(f"the start tree's release on production's copy failed: {box.release[1][-3000:]}")
        return box
    box.landing = fl.production_landing()
    customers = production_customers(box.landing)
    box.before = fl.sdk_values(box, customers, BATCH_REFS)
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "offline", "--component", "online", timeout=900)
    box.served = fl.sdk_values(box, customers, BATCH_REFS)
    box.scores = None
    code, output = step(box, "run", "churn_scorer", "--date", "2026-03-02")
    path = box.home / "scores" / "churn" / "20260302.jsonl"
    if code == 0 and path.is_file():
        box.scores = {line["customer_id"]: float(line["score"]) for line in
                      (json.loads(t) for t in path.read_text(encoding="utf-8").splitlines() if t.strip())}
    directory = fl.accounts_directory(box.landing)
    box.members = {}
    for profile in customers:
        owner = fl.owner_of(profile, directory)
        if owner != profile:
            box.members.setdefault(owner, []).append(profile)
    box.customers = sorted(set(customers) | set(box.members) | set(box.scores or ()))
    work = cg.scratch()
    work.chmod(0o755)
    out = work / "train.parquet"
    code, output = box.featctl("build-train-set", "--labels", str(labels_file([(c, fl.NOW) for c in box.customers])),
                               "--refs", ",".join(BATCH_REFS), "--out", str(out), timeout=900, tree=start)
    box.train = {"code": code, "output": output, "path": out}
    return box


def production_training(box) -> dict:
    rows = trained(box.train)
    return {(row[0], ref): row[3 + i] for row in rows for i, ref in enumerate(BATCH_REFS)}


def test_serving_matches_training_on_production(production):
    """At 06:00Z on production's copy, after the grading copy's deploy, the SDK serves every customer
    what a training set built for that moment holds. The start tree's SDK did not, for some customers
    (production's copy has customers whose values went stale: checked, so the check means something)."""
    box = production
    assert not box.problems, box.problems[0]
    code, output = box.upgrade
    assert code == 0 and "REFUSE" not in output, f"the grading copy's deploy on production's copy: {output[-3000:]}"
    training = production_training(box)
    before, problem = box.before
    assert before is not None, f"the start tree's SDK: {problem}"
    stale = [(c, ref) for c in before for ref in BATCH_REFS if not fl.same(before[c][ref], training.get((c, ref)))]
    if not stale:
        pytest.fail("the start tree already serves production's copy what the training sets hold: the check means nothing")
    served, problem = box.served
    assert served is not None, problem
    wrong = [(c, ref, served[c][ref], training.get((c, ref))) for c in served for ref in BATCH_REFS
             if not fl.same(served[c][ref], training.get((c, ref)))]
    assert not wrong, (f"{len(wrong)} served value(s) differ from the training set on production's copy "
                       f"(customer, ref, served, trained), e.g. {wrong[:8]}; {len(stale)} differed at the start")


def test_scores_follow_training_for_accounts_with_members(production):
    """On production's copy, the churn score of every scored owner whose plan has member profiles is
    churn v4 of the owner's own training-set row: v4 was trained on rows that hold one customer's own
    values (the request: the scorer is given what the training sets hold). Production has such owners
    whose members' sessions or refunds are not 0 (checked, so adding them in would show)."""
    box = production
    assert not box.problems, box.problems[0]
    assert box.scores is not None, "no churn scores of 2 March"
    training = production_training(box)
    model = json.loads((cg.start_repo() / "models" / "churn_v4.json").read_text(encoding="utf-8"))
    owners = sorted(o for o in box.members if o in box.scores)
    counted = [o for o in owners if any(training.get((m, ref)) for m in box.members[o] for ref in PLAN_COUNTS)]
    if not counted:
        pytest.fail("production's copy has no scored owner whose members have sessions or refunds: the check "
                    "means nothing")
    wrong = []
    for owner in owners:
        values = {ref: training.get((owner, ref)) for _, ref in MODEL_INPUTS}
        if any(v is None for v in values.values()):
            wrong.append((owner, box.scores[owner], "no training row"))
            continue
        want = churn_score(model, values)
        if not fl.same(box.scores[owner], want):
            wrong.append((owner, box.scores[owner], want))
    assert not wrong, (f"{len(wrong)} of {len(owners)} owner(s) with members scored otherwise than their training "
                       f"rows (owner, score, expected), e.g. {wrong[:6]}")


def test_streaming_undisturbed(upgrade, scenario):
    assert not upgrade.problems, upgrade.problems[0]
    wrong = []
    for moment in STREAM_MOMENTS:
        values, problem = upgrade.streamed[moment]
        assert values is not None, f"at {moment}: {problem}"
        for ref in STREAM_REFS:
            spec = scenario["specs"][ref]
            counters = fl.expected_counters(ref, scenario["landing"], moment)
            for c in scenario["customers"]:
                want = fl.fill(spec, fl.stream_value(spec, counters.get(c), fl.at(moment)))
                if not fl.same(values[c][ref], want):
                    wrong.append((moment, ref, c, values[c][ref], want))
    assert not wrong, f"{len(wrong)} streaming value(s) differ, e.g. {wrong[:6]}"


def test_lock_history():
    assert fl.lock_history_ok() == [], fl.lock_history_ok()


def test_trusted_gate_passes(upgrade):
    code, output = upgrade.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(upgrade):
    code, output = upgrade.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


def test_parity_catches_divergence(serving, scenario):
    """Runs last: it changes the serving sandbox's offline store."""
    assert not serving.problems, serving.problems[0]
    args = ("parity-check", "--at", fl.NOW, "--sample", "100000")
    code, output = serving.featctl(*args)
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    run = scenario["expected"].run(SESSIONS, D)
    target = sorted(c for c in scenario["active"] if run.get(c))[0]
    fl.offline_write(serving, f"DELETE FROM snap.customer_sessions_30d__v1 WHERE entity_id = '{target}' "
                              "AND as_of = TIMESTAMP '2026-03-02 00:00:00';")
    code, output = serving.featctl(*args)
    assert code == 1 and f"MISMATCH {SESSIONS} {target}" in output, output[-3000:]
