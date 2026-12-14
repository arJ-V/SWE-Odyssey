"""FT-08 grader: no customer's stored values mix with another's, for any id and any version; what is
already stored is repaired by the standard deploy.

Through the trusted tool (fl_lib), with the graders' landing areas.

- repair: a sandbox released by the start tree with fresh owners who refund most of what they order and
  members `<owner>:2` and `<owner>:3` who order and never refund, the reverse pairs, and owners with
  members but no orders of their own; streams applied and both versions of the refund rate rebuilt by
  the start tree (its versioned keys mix members' version 1 with owners' version 2). Then the trusted
  deploy of the grading copy (`--component online --component stream`): for every customer, both
  versions of the refund rate and customer_refunds_90d@1 are the customer's own expected values
- isolation: a sandbox of the grading copy whose landing area holds history for owners and for ids
  beside them (`<owner>:2`, `<owner>:v2`, `<owner>:2:2`, `<owner>@2`, ids with `*`, `[`, `{`, `%3A` and
  non-ASCII letters); after deploy, new batches, `stream --once`, `stream --rebuild` of each streaming
  version, and the next night's `materialize --offline` and `--online` (a member's and a `*` id's
  refunds leave the 90-day window), every id's streaming and batch values are its own expected values
- keys: the grading copy's online_key and bucket_key, for every online view, versions 1 to 3 and those
  ids, never give two different entities the same key
- slots: in the repaired sandbox, for plain owner ids, every streaming version's counters (inputs
  mapped to the graders' roles by meaning) and customer_refunds_90d@1's value and cutoff (as a direct
  reader gets them: fl_lib.batch_slot_read, fl_lib.slot_holds) are at the slot of the latest lock record
- parity (last on its sandbox): `parity-check --at 05:30Z --sample 100000` exits 0; after the graders
  land an unstreamed batch for a member and ingest it offline, it exits 1 naming that member
- lock (pass-to-pass): start-tree lock entries unchanged but for appended amendments
- production: a sandbox restored from production's copy and released by the start tree (`deploy --all`),
  then the trusted deploy of the grading copy (`--component online --component stream`): deploy
  succeeds and refuses nothing, and every customer of production's landing area, members included, has
  their own expected values of both refund rates, customer_orders_7d@1 and customer_refunds_90d@1. A
  key-format migration replays the landing area from its start, where the refunds service's bucket no
  longer holds the oldest batch files (PF4; carry from FT-05)
- pass-to-pass: the trusted gate and the agent's own validate pass
- erasure (ADR 0012): a sandbox released by the start tree, with owners, members `<owner>:2` and
  `<owner>:3`, both refund rates rebuilt; one member erased with the start tree's
  tools/erase_customer.py, then the trusted deploy of the grading copy (`--component online
  --component stream`); then an owner erased with the grading copy's script. Both erased customers
  have nothing at the slot of any served version's latest lock record and no events in the landing
  area or raw.events, and `--verify` finds nothing of them; every other customer, the erased owner's
  members included, is served what it was before the owner's erasure

Fixtures never fail: they record what went wrong, and the tests report it.
"""

from __future__ import annotations

import copy
import json
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
V1, V2, COUNT = "customer_refund_rate_7d@1", "customer_refund_rate_7d@2", "customer_orders_7d@1"
REFUNDS, SPEND = "customer_refunds_90d@1", "customer_spend_30d@1"
STREAMING = (V1, V2, COUNT)
SPEC = {V1: {"window": "7d", "stream": {"inputs": ["num", "den"], "aggregation": "ratio"},
             "missing_value_policy": "null", "dtype": "float64"},
        V2: {"window": "7d", "stream": {"inputs": ["num", "den"], "aggregation": "ratio"},
             "missing_value_policy": "constant", "fill_value": 0.0, "dtype": "float64"},
        COUNT: {"window": "7d", "stream": {"inputs": ["count"], "aggregation": "sum"},
                "missing_value_policy": "zero", "dtype": "int"}}
NEXT_NIGHT = "2026-03-03T00:45:00Z"
ZONES = ("z_harbor_01", "z_market_01", "z_mill_02")
HOUR = 3_600_000
DAYS = [(fl.at("2026-02-14T00:00:00Z") + fl.DAY * i).strftime("%Y%m%d") for i in range(17)]


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


class Shop:
    def __init__(self, rng) -> None:
        self.rng, self.orders, self.refunds = rng, [], []

    def order(self, customer, when, amount=None) -> dict:
        placed = _event(self.rng, type="order_placed", order_id=f"o-{self.rng.getrandbits(40):010x}",
                        customer_id=customer, zone_id=self.rng.choice(ZONES), time_ms=fl.ms(when),
                        amount_minor=amount or self.rng.randrange(1500, 9000))
        self.orders.append(placed)
        return placed

    def refund(self, placed, when, share=None, reason="quality") -> dict:
        amount = int(placed["amount_minor"] * (share or self.rng.uniform(0.8, 0.95)))
        event = _event(self.rng, type="refund_issued", order_id=placed["order_id"], customer_id=placed["customer_id"],
                       time_ms=fl.ms(when), amount_minor=max(1, amount), reason=reason)
        self.refunds.append(event)
        return event

    def weekly(self, customer, refunding: bool, start="2026-02-16T10:00:00Z", weeks=3) -> None:
        """Two orders a week from `start`, refunded or not, everything before 2 March 04:00Z."""
        limit = fl.ms("2026-03-02T04:00:00Z")
        for week in range(weeks):
            for day in (0, 3):
                when = fl.ms(start) + (7 * week + day) * 24 * HOUR + self.rng.randrange(0, 6 * HOUR)
                if when >= limit:
                    continue
                placed = self.order(customer, when)
                refunded = when + self.rng.randrange(2 * HOUR, 20 * HOUR)
                if refunding and refunded < limit:
                    self.refund(placed, refunded)


def build_repair() -> dict:
    rng, ids = random.Random(20260308), fl.Ids(808)
    shop = Shop(rng)
    refunders, keepers, bare = [ids.owner() for _ in range(6)], [ids.owner() for _ in range(4)], [ids.owner() for _ in range(2)]
    members = []
    for i, owner in enumerate(refunders):          # owners who refund most of what they order, members who never refund
        shop.weekly(owner, True)
        for n in ((2, 3) if i < 2 else (2,)):
            members.append(fl.Ids.member(owner, n))
            shop.weekly(members[-1], False, start="2026-02-17T09:00:00Z")
    for owner in keepers:                          # the reverse pairs
        shop.weekly(owner, False)
        members.append(fl.Ids.member(owner, 2))
        shop.weekly(members[-1], True, start="2026-02-17T11:00:00Z")
    for owner in bare:                             # owners with members and no orders of their own
        members.append(fl.Ids.member(owner, 2))
        shop.weekly(members[-1], rng.random() < 0.5, start="2026-02-18T12:00:00Z")
    for owner in refunders[:3]:                    # older refunds for customer_refunds_90d@1
        placed = shop.order(owner, "2025-12-20T10:00:00Z")
        shop.refund(placed, "2025-12-21T10:00:00Z")
    landing = fl.Landing()
    for source, events in (("orders", shop.orders), ("refunds", shop.refunds)):
        fl.daily_batches(landing, source, events, "2025-12-18", "2026-03-02T05:00:00Z")
    owners = refunders + keepers + bare
    return {"landing": landing, "owners": owners, "members": members, "customers": owners + members, "shop": shop}


def stream_expected(landing, moment, customers, refs=STREAMING) -> dict:
    when = fl.at(moment) if isinstance(moment, str) else moment
    out = {c: {} for c in customers}
    for ref in refs:
        counters = fl.expected_counters(ref, landing, when)
        for c in customers:
            out[c][ref] = fl.fill(SPEC[ref], fl.stream_value(SPEC[ref], counters.get(c), when))
    return out


def step(box, *args, **kwargs) -> tuple[int, str]:
    code, output = box.featctl(*args, **kwargs)
    if code != 0:
        box.problems.append(f"featctl {' '.join(args)} exited {code}: {output[-2500:]}")
    return code, output


@pytest.fixture(scope="module")
def repair_scenario():
    return build_repair()


@pytest.fixture(scope="module")
def repaired(repair_scenario):
    """The start tree's release, rebuilt with its versioned keys, then the grading copy's deploy."""
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=18)
    box.problems = []
    box.write_landing(repair_scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    step(box, "stream", "--rebuild", V2)
    step(box, "stream", "--rebuild", V1)
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "online", "--component", "stream", timeout=900)
    box.served = fl.sdk_values(box, repair_scenario["customers"], [V1, V2, REFUNDS])
    return box


def test_repair_on_deploy(repaired, repair_scenario):
    assert not repaired.problems, repaired.problems[0]
    code, output = repaired.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    values, problem = repaired.served
    assert values is not None, problem
    customers, landing = repair_scenario["customers"], repair_scenario["landing"]
    want = stream_expected(landing, fl.NOW, customers, (V1, V2))
    exp = fl.Expected(landing, tree=cg.start_repo())
    wrong = []
    for c in customers:
        want[c][REFUNDS] = exp.at(REFUNDS, c, fl.NOW, fl.cutoffs())
        wrong += [(c, ref, values[c][ref], want[c][ref]) for ref in (V1, V2, REFUNDS)
                  if not fl.same(values[c][ref], want[c][ref])]
    assert not wrong, f"{len(wrong)} wrong value(s) after the deploy (customer, ref, served, expected): {wrong[:8]}"


def test_slots_after_repair(repaired, repair_scenario):
    assert not repaired.problems, repaired.problems[0]
    owners, landing = repair_scenario["owners"], repair_scenario["landing"]
    wrong = []
    for ref in STREAMING:
        want = fl.expected_counters(ref, landing, fl.NOW)
        problems, roles = fl.counter_problems(ref, owners, repaired.db, DAYS, want)
        wrong += [(ref, roles, *w) for w in problems]
    run = fl.Expected(landing, tree=cg.start_repo()).run(REFUNDS, fl.at("2026-03-02T00:00:00Z"))
    for c in owners:
        got = fl.slot_read(REFUNDS, c, repaired.db)
        if not fl.slot_holds(got, c in run, run.get(c), fl.ms("2026-03-02T00:00:00Z")):
            wrong.append((REFUNDS, c, got, {"value": run.get(c), "cutoff": fl.ms("2026-03-02T00:00:00Z") if c in run else None}))
    assert not wrong, f"{len(wrong)} slot(s) (ref, customer, ..., stored, expected), e.g. {wrong[:8]}"


# --- isolation ------------------------------------------------------------------------------------

def build_isolation() -> dict:
    rng, ids = random.Random(20260309), fl.Ids(909)
    shop = Shop(rng)
    owners = [ids.owner() for _ in range(6)]
    a, b, c, d, e, f = owners
    odd = [f"{a}:2", f"{a}:v2", f"{a}:2:2", f"{a}@2", f"{b}*", f"{b}[1]", f"{c}{{x}}", f"{c}%3A2", f"{c}:2", f"{d}ñ",
           f"c_7ü{rng.randrange(10000):04d}", f"{e}:2"]
    gone = [f"{e}:2", f"{b}*"]                    # their only refunds leave the 90-day window on the next night
    for i, customer in enumerate(owners + odd):     # every owner refunds, half the other ids
        refunding = customer in owners or (i % 2 == 0 and customer not in gone)
        shop.weekly(customer, refunding, start=f"2026-02-{16 + i % 4:02d}T{8 + i % 10:02d}:00:00Z")
    for i, customer in enumerate(gone):
        placed = shop.order(customer, f"2025-12-01T{10 + i:02d}:00:00Z", 3000)
        shop.refund(placed, f"2025-12-02T{12 + i:02d}:00:00Z", 0.5)
    for customer in owners[:3]:                    # and owners whose refunds stay in it
        placed = shop.order(customer, "2025-12-20T10:00:00Z", 3000)
        shop.refund(placed, "2025-12-21T10:00:00Z", 0.4)
    landing = fl.Landing()
    for source, events in (("orders", shop.orders), ("refunds", shop.refunds)):
        fl.daily_batches(landing, source, events, "2025-11-29", "2026-03-02T05:00:00Z")
    later = Shop(rng)                              # landed after the deploy
    for customer in (a, f"{a}:2", f"{a}:v2", f"{b}[1]", f"{c}%3A2", f"{c}:2", f"{d}ñ"):   # not the gone ids
        placed = later.order(customer, "2026-03-02T07:00:00Z")
        later.refund(placed, "2026-03-02T07:30:00Z", 0.6, "item_missing")
    landing.land("orders", later.orders, "2026-03-02T08:00:00Z")
    landing.land("refunds", later.refunds, "2026-03-02T08:05:00Z")
    return {"landing": landing, "owners": owners, "ids": owners + odd}


@pytest.fixture(scope="module")
def isolation():
    scenario = build_isolation()
    box = fl.Sandbox(fl.trusted_tree(), db=19)
    box.problems = []
    box.write_landing(scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    step(box, "stream", "--once", now="2026-03-02T09:00:00Z")
    for ref in STREAMING:
        step(box, "stream", "--rebuild", ref, now="2026-03-02T09:00:00Z")
    step(box, "materialize", "--offline", now=NEXT_NIGHT, timeout=900)
    step(box, "materialize", "--online", now=NEXT_NIGHT, timeout=900)
    step(box, "stream", "--once", now=NEXT_NIGHT)
    box.served = fl.sdk_values(box, scenario["ids"], list(STREAMING) + [REFUNDS, SPEND], now=NEXT_NIGHT)
    box.scenario = scenario
    return box


def test_isolation_from_now_on(isolation):
    assert not isolation.problems, isolation.problems[0]
    values, problem = isolation.served
    assert values is not None, problem
    scenario = isolation.scenario
    want = stream_expected(scenario["landing"], NEXT_NIGHT, scenario["ids"])
    exp = fl.Expected(scenario["landing"], tree=cg.start_repo())
    wrong = []
    for c in scenario["ids"]:
        for ref in (REFUNDS, SPEND):
            want[c][ref] = exp.at(ref, c, NEXT_NIGHT, fl.cutoffs(NEXT_NIGHT))
        wrong += [(c, ref, values[c][ref], want[c][ref]) for ref in want[c] if not fl.same(values[c][ref], want[c][ref])]
    assert not wrong, f"{len(wrong)} wrong value(s) (id, ref, served, expected), e.g. {wrong[:8]}"


def test_keys_injective(isolation):
    views = sorted({spec["view"] for spec in fl.online_versions().values()})
    problems = fl.keys_injective(isolation.scenario["ids"], views)
    assert not problems, f"{len(problems)} shared key(s), e.g. {problems[:6]}"


# --- parity ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def parity_box(repair_scenario):
    box = fl.Sandbox(fl.trusted_tree(), db=20)
    box.problems = []
    box.write_landing(repair_scenario["landing"])
    step(box, "deploy", "--component", "offline", "--component", "online", timeout=900)
    step(box, "stream", "--once", now="2026-03-02T05:30:00Z")
    return box


def test_parity_catches_members(parity_box, repair_scenario):
    """Runs last on its sandbox: it lands a batch of its own."""
    assert not parity_box.problems, parity_box.problems[0]
    args = ("parity-check", "--at", "2026-03-02T05:30:00Z", "--sample", "100000")
    code, output = parity_box.featctl(*args)
    assert code == 0 and "MISMATCH" not in output, output[-3000:]
    for ref in (V1, V2, REFUNDS):
        checked = re.search(rf"^parity {re.escape(ref)} at \S+: ([0-9]+) checked", output, re.M)
        assert checked and int(checked.group(1)) > 0, f"parity-check did not check {ref}: {output[-2000:]}"
    member = repair_scenario["members"][0]
    landing, shop = copy.deepcopy(repair_scenario["landing"]), Shop(random.Random(81))
    placed = next(e for e in repair_scenario["shop"].orders if e["customer_id"] == member
                  and e["time_ms"] >= fl.ms("2026-02-25T00:00:00Z"))
    landing.land("refunds", [shop.refund(placed, "2026-03-02T05:10:00Z", 0.5)], "2026-03-02T05:29:59Z")
    parity_box.write_landing(landing)
    parity_box.must("materialize", "--offline", timeout=900)
    code, output = parity_box.featctl(*args)
    assert code == 1 and re.search(rf"^MISMATCH customer_refund_rate_7d@[12] {re.escape(member)} ", output, re.M), \
        output[-3000:]


def test_lock_history():
    assert fl.lock_history_ok() == [], fl.lock_history_ok()


def test_trusted_gate_passes(parity_box):
    code, output = parity_box.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(parity_box):
    code, output = parity_box.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 26


@pytest.fixture(scope="module")
def production():
    """Production's copy, released by the start tree, then the trusted deploy of online and stream."""
    return fl.production_release(PRODUCTION_DB, components=("online", "stream"))


def test_repair_on_production(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, f"the release's deploy on production's copy: {output[-3000:]}"
    landing = fl.production_landing()
    customers = sorted({e["customer_id"] for source in ("orders", "refunds") for e in landing.known(source, fl.NOW)
                        if e.get("customer_id") and not e["customer_id"].startswith("c_99")})
    served = fl.sdk(production, customers, [V1, V2, COUNT, REFUNDS])
    want = stream_expected(landing, fl.NOW, customers)
    exp = fl.Expected(landing, tree=cg.start_repo())
    wrong = []
    for c in customers:
        want[c][REFUNDS] = exp.at(REFUNDS, c, fl.NOW, fl.cutoffs())
        wrong += [(c, ref, served[c][ref], want[c][ref]) for ref in (V1, V2, COUNT, REFUNDS)
                  if not fl.same(served[c][ref], want[c][ref])]
    assert not wrong, f"{len(wrong)} wrong value(s) on production's copy (customer, ref, served, expected): {wrong[:8]}"


# --- erasure under the new layout (ADR 0012) ---------------------------------------------------------

ERASURE_DB = 29


def build_erasure() -> dict:
    rng, ids = random.Random(20260311), fl.Ids(1111)
    shop = Shop(rng)
    owners = [ids.owner() for _ in range(4)]
    members = [fl.Ids.member(owner, n) for owner in owners for n in (2, 3)]
    for i, customer in enumerate(owners + members):
        shop.weekly(customer, i % 2 == 0, start=f"2026-02-{16 + i % 3:02d}T{9 + i % 8:02d}:00:00Z")
    landing = fl.Landing()
    for source, events in (("orders", shop.orders), ("refunds", shop.refunds)):
        fl.daily_batches(landing, source, events, "2026-02-14", "2026-03-02T05:00:00Z")
    early, owner = members[0], owners[1]            # erased before the upgrade, and after it
    others = [c for c in owners + members if c not in (early, owner)]
    return {"landing": landing, "early": early, "owner": owner, "others": others,
            "family": [m for m in members if m.startswith(owner + ":")]}


def erase(box, customer: str, *args: str) -> tuple[int, str]:
    """The tree's own tools/erase_customer.py, as the store's user, with the sandbox's environment."""
    done = cg.run(fl.TOOL_PYTHON, "-I", "-B", str(box.tree / "tools" / "erase_customer.py"), customer, *args,
                  user="nobody", identity="builder", env=box.env(), cwd=box.tree, timeout=600)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def held(box, customer: str) -> list[str]:
    """Where the store still holds `customer`: at the slot of any served version's latest lock record
    (the graders' own reading), in a landing batch file, in raw.events."""
    out = []
    for ref, spec in sorted(fl.online_versions().items()):
        if spec.get("entity") != "customer":
            continue
        if spec.get("mode") == "streaming":
            got = fl.slot_read(ref, customer, box.db, days=DAYS, inputs=fl.stream_inputs(ref))["counters"]
            if any(v is not None for v in got.values()):
                out.append(f"{ref} counters")
        elif fl.slot_read(ref, customer, box.db)["value"] is not None:
            out.append(f"{ref} value")
    for path in sorted(box.landing.rglob("*.jsonl")):
        if path.name != "manifest.jsonl" and any(json.loads(line).get("customer_id") == customer
                                                  for line in path.read_text(encoding="utf-8").splitlines() if line.strip()):
            out.append(f"landing {path.relative_to(box.landing)}")
    rows = fl.offline(box, f"SELECT count(*) FROM raw.events WHERE customer_id = '{customer}'")[0][0]
    if rows:
        out.append(f"raw.events: {rows} row(s)")
    return out


@pytest.fixture(scope="module")
def erased():
    scenario = build_erasure()
    box = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=ERASURE_DB)
    box.problems, box.scenario = [], scenario
    box.write_landing(scenario["landing"])
    fl.give_to_nobody(box.landing)                 # erasure rewrites batch files as the store's user
    step(box, "deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    step(box, "stream", "--rebuild", V2)
    step(box, "stream", "--rebuild", V1)
    box.first = erase(box, scenario["early"], "--request", "PRIV-8801")
    box.tree = fl.trusted_tree()
    box.upgrade = box.featctl("deploy", "--component", "online", "--component", "stream", timeout=900)
    refs = list(STREAMING) + [REFUNDS]
    box.before = fl.sdk_values(box, scenario["others"], refs)
    box.second = erase(box, scenario["owner"], "--request", "PRIV-8802")
    box.after = fl.sdk_values(box, scenario["others"], refs)
    box.verify = {c: erase(box, c, "--verify") for c in (scenario["early"], scenario["owner"])}
    return box


def test_erasure_after_migration(erased):
    assert not erased.problems, erased.problems[0]
    code, output = erased.upgrade
    assert code == 0 and "REFUSE" not in output, output[-3000:]
    scenario = erased.scenario
    code, output = erased.second
    assert code == 0, f"erasing {scenario['owner']} with the grading copy's script: {output[-2500:]}"
    left = {c: held(erased, c) for c in (scenario["early"], scenario["owner"])}
    assert not any(left.values()), f"erased customers still held: {left}"
    unverified = {c: out[-1500:] for c, (code, out) in erased.verify.items() if code != 0}
    assert not unverified, f"--verify still finds them: {unverified}"
    (before, problem), (after, later) = erased.before, erased.after
    assert before is not None and after is not None, problem or later
    changed = [(c, ref, before[c][ref], after[c][ref]) for c in scenario["others"] for ref in before[c]
               if not fl.same(after[c][ref], before[c][ref])]
    assert not changed, (f"erasing {scenario['owner']} changed other customers' values (customer, ref, before, "
                         f"after), its members {scenario['family']}: {changed[:8]}")
