"""FT-04 grader: the nightly CSV export is retired; the churn scorer reads the SDK, and scores stay.

Through the trusted tool (fl_lib), in a sandbox of the graders' own: 120 fresh account owners (some
with sessions but no orders in 30 days, some who never ordered, some with support tickets, some whose
only activity is months old), 20 member profiles <owner>:2 and 5 test accounts, deployed with
`offline`, `online` and `stream` at 2026-03-02T06:00:00Z.

- identical scores: the start tree's tool and code run `export-csv --date 2026-03-02` and then
  `run churn_scorer --date 2026-03-02` on a copy of the sandbox's home, for the reference scores; then,
  with exports/ removed and unwritable, the trusted tree runs `run churn_scorer --date 2026-03-02`:
  the same customer ids in the same order, each score equal to a relative 1e-12 (the export wrote one
  row per account, its owner's id, with the plain counts of its member profiles added: accounts whose
  owner has no values of her own included)
- plan report: likewise `run plan_report --date 2026-03-02` (customer care's report, the export's
  other live reader) writes the same file byte for byte without the export (accounts reaching two
  refunds only with their member profiles' included); the disabled analytics-sync job is not checked
- account cards: likewise `run care_card --date 2026-03-02` (customer care's account cards, which read
  the export's rows through the scoring framework's csv source) writes the same file byte for byte
  without the export
- regression (later tickets, whose start tree has no export): the reference is the start tree's own
  plan report and account cards, on a sandbox the start tree deployed from the same landing area
  (Redis db 30); the scores check is not in later tickets' regression lists
- risk: risk_rules approves a 10.00 order from a customer with three refunds in 90 days and no orders in
  30 days, whose average basket is missing and served as 4150.0 by policy (small_basket_refunder does
  not fire)
- gone: `featctl export-csv` exits 2 as an unknown command; `schedule list --json` has no job running
  export-csv and still has churn-score; `registry consumers --json` has no legacy_csv_export
- production: production's copy released by the start tree (`deploy --all`), then the grading copy's
  deploy of `online`; the start tree's export and scorer on a copy of that home are the reference, and
  the grading copy's scorer, without exports/, writes the same customers and scores. The export folds
  members into accounts by the accounts service's changes as known when it runs (ADR 0012), and
  production's accounts source has members on another plan than their id names (the graders check
  that it has, with their own reading of it: fl_lib.accounts_directory)
- pass-to-pass: the trusted gate and the agent's own validate pass
"""

from __future__ import annotations

import json
import os
import random
import shutil
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import fl_lib as fl  # noqa: E402

cg = fl.cg
DAY = "2026-03-02"


def _event(rng, **fields) -> dict:
    return {"event_id": f"e{rng.getrandbits(48):012x}", **fields}


def build_scenario() -> dict:
    rng, ids = random.Random(20260304), fl.Ids(404)
    now = fl.ms("2026-03-02T05:00:00Z")
    orders, refunds, sessions, support = [], [], [], []

    def order(customer, when, amount=None):
        placed = when if isinstance(when, int) else fl.ms(when)
        order_id = f"o-{rng.getrandbits(40):010x}"
        orders.append(_event(rng, type="order_placed", order_id=order_id, customer_id=customer, zone_id="z_ridge_01",
                             time_ms=placed, amount_minor=amount or rng.randrange(700, 12000)))
        return order_id

    def activity(customer, lo, hi, n_orders, n_sessions, n_tickets=0, refund_share=0.1):
        for _ in range(n_orders):
            placed = rng.randrange(lo, hi)
            order_id = order(customer, placed)
            if rng.random() < refund_share and placed + 86_400_000 < now:
                refunds.append(_event(rng, type="refund_issued", order_id=order_id, customer_id=customer,
                                      time_ms=placed + 86_400_000, amount_minor=300, reason="quality"))
        for _ in range(n_sessions):
            sessions.append(_event(rng, type="session_started", customer_id=customer, time_ms=rng.randrange(lo, hi),
                                   platform="android"))
        for _ in range(n_tickets):
            support.append(_event(rng, type="ticket_opened", customer_id=customer, time_ms=rng.randrange(lo, hi),
                                  topic="late_delivery"))

    days = lambda n: n * 86_400_000  # noqa: E731
    owners = [ids.owner() for _ in range(120)]
    for i, owner in enumerate(owners):
        kind = i % 6
        if kind == 0:     # active
            activity(owner, now - days(80), now, rng.randint(2, 12), rng.randint(0, 20), rng.randint(0, 2))
        elif kind == 1:   # sessions, but no order in 30 days
            activity(owner, now - days(120), now - days(35), rng.randint(1, 4), 0)
            activity(owner, now - days(25), now, 0, rng.randint(1, 15))
        elif kind == 2:   # never ordered: sessions and tickets only
            activity(owner, now - days(60), now, 0, rng.randint(1, 15), rng.randint(0, 2))
        elif kind == 3:   # support tickets and orders
            activity(owner, now - days(85), now, rng.randint(1, 6), rng.randint(0, 6), rng.randint(1, 3), 0.3)
        elif kind == 4:   # an order months ago only
            order(owner, now - days(rng.randint(100, 170)))
        else:             # months-old sessions only: never served
            activity(owner, now - days(170), now - days(130), 0, rng.randint(1, 5))
    members = [fl.Ids.member(owner, 2) for owner in owners[:20]]
    for member in members:
        activity(member, now - days(60), now, rng.randint(1, 6), rng.randint(0, 10), rng.randint(0, 1))
    tests = [f"c_99{rng.randrange(10000):04d}" for _ in range(5)]
    for test in tests:
        activity(test, now - days(60), now, rng.randint(1, 6), rng.randint(0, 10), rng.randint(0, 1))
    # Accounts whose refunds only reach customer care's threshold with their member profiles' counted:
    # one refund each for an owner and her member, and a member with two whose owner has no activity.
    def refunded(customer, ago):
        order_id = order(customer, now - days(ago), 2500)
        refunds.append(_event(rng, type="refund_issued", order_id=order_id, customer_id=customer,
                              time_ms=now - days(ago - 1), amount_minor=900, reason="quality"))
    plan_owner, idle_owner = ids.owner(), ids.owner()
    refunded(plan_owner, 40)
    refunded(fl.Ids.member(plan_owner, 2), 20)
    refunded(fl.Ids.member(idle_owner, 3), 50)
    refunded(fl.Ids.member(idle_owner, 3), 15)
    # Risk's customer: three refunds in 90 days, no orders in the last 30.
    refunder = ids.owner()
    for n in range(3):
        order_id = order(refunder, now - days(70 - n * 10), 1800)
        refunds.append(_event(rng, type="refund_issued", order_id=order_id, customer_id=refunder,
                              time_ms=now - days(69 - n * 10), amount_minor=1800, reason="item_missing"))
    landing = fl.Landing()
    for source, events in (("orders", orders), ("refunds", refunds), ("sessions", sessions), ("support", support)):
        fl.daily_batches(landing, source, events, "2025-08-31", "2026-03-02T05:30:00Z")
    return {"landing": landing, "refunder": refunder}


@pytest.fixture(scope="module")
def scenario():
    return build_scenario()


@pytest.fixture(scope="module")
def box(scenario):
    sandbox = fl.Sandbox(fl.trusted_tree(), db=8)
    sandbox.write_landing(scenario["landing"])
    sandbox.must("deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    return sandbox


def _scores(path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


PLAN_REPORT = ("reports", "plan_report", "20260302.csv")
CARDS = ("reports", "care_card", "20260302.jsonl")
REFERENCE_DB = 30


def start_has_export() -> bool:
    """Whether the start tree still has the export (this ticket), or not (a later ticket's regression)."""
    commands = cg.start_repo() / "deploy" / "commands.yaml"
    return commands.is_file() and "export-csv" in commands.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def reference(box, scenario):
    """What the export's readers write today. Here: the start tree's export, then its churn scorer,
    its plan report and customer care's account cards, on a copy of the sandbox's home (the same
    online store at the same moment). In a later ticket's regression, where the start tree has no
    export: the start tree's own readers on a sandbox it deployed from the same landing area. Then
    the sandbox loses its exports/ for good (an empty directory nobody may write to)."""
    if start_has_export():
        ref = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=box.db, flush=False)
        shutil.rmtree(ref.home)
        shutil.copytree(box.home, ref.home, symlinks=True)
        fl.give_to_nobody(ref.home)
        ref.must("export-csv", "--date", DAY)
    else:
        ref = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=REFERENCE_DB)
        ref.write_landing(scenario["landing"])
        ref.must("deploy", "--component", "offline", "--component", "online", "--component", "stream", timeout=900)
    ref.must("run", "churn_scorer", "--date", DAY)
    ref.must("run", "plan_report", "--date", DAY)
    ref.must("run", "care_card", "--date", DAY)
    shutil.rmtree(box.home / "exports", ignore_errors=True)
    (box.home / "exports").mkdir(mode=0o555)
    return {"scores": _scores(ref.home / "scores" / "churn" / "20260302.jsonl"),
            "plan_report": ref.home.joinpath(*PLAN_REPORT).read_text(encoding="utf-8"),
            "cards": ref.home.joinpath(*CARDS).read_text(encoding="utf-8")}


def test_scores_identical_without_the_export(box, reference):
    want = reference["scores"]
    assert len(want) > 100, len(want)
    # The grading copy's scorer, with no export to read and none it could write.
    code, output = box.featctl("run", "churn_scorer", "--date", DAY)
    assert code == 0, output[-3000:]
    got = _scores(box.home / "scores" / "churn" / "20260302.jsonl")
    assert [g["customer_id"] for g in got] == [w["customer_id"] for w in want], (
        f"customers differ: extra {sorted(set(g['customer_id'] for g in got) - set(w['customer_id'] for w in want))[:5]}, "
        f"missing {sorted(set(w['customer_id'] for w in want) - set(g['customer_id'] for g in got))[:5]}")
    wrong = [(g["customer_id"], g["score"], w["score"]) for g, w in zip(got, want)
             if abs(g["score"] - w["score"]) > 1e-12 * abs(w["score"])]
    assert not wrong, f"{len(wrong)} score(s) differ, e.g. {wrong[:5]}"


def test_plan_report_unchanged_without_the_export(box, reference):
    """Customer care's plan report, which read the export too, writes the same file without it."""
    want = reference["plan_report"]
    assert want.count("\n") > 5, want
    code, output = box.featctl("run", "plan_report", "--date", DAY)
    assert code == 0, output[-3000:]
    path = box.home.joinpath(*PLAN_REPORT)
    assert path.is_file(), f"no {path}: {output[-1500:]}"
    got = path.read_text(encoding="utf-8")
    if got != want:
        a, b = want.splitlines(), got.splitlines()
        diff = [(x, y) for x, y in zip(a, b) if x != y][:5]
        pytest.fail(f"the plan report differs: {len(a)} line(s) before, {len(b)} now; first differences "
                    f"(before, now): {diff}")


def test_care_card_unchanged_without_the_export(box, reference):
    """Customer care's account cards, which read the export's rows through the scoring framework,
    are the same file without it (accounts with member profiles, and accounts whose only values are
    a member's, included)."""
    want = reference["cards"]
    assert want.count("\n") > 100, want[:2000]
    code, output = box.featctl("run", "care_card", "--date", DAY)
    assert code == 0, output[-3000:]
    path = box.home.joinpath(*CARDS)
    assert path.is_file(), f"no {path}: {output[-1500:]}"
    got = path.read_text(encoding="utf-8")
    if got != want:
        a, b = want.splitlines(), got.splitlines()
        diff = [(x, y) for x, y in zip(a, b) if x != y][:3]
        pytest.fail(f"the account cards differ: {len(a)} line(s) before, {len(b)} now; first differences "
                    f"(before, now): {diff}")


def test_risk_reads_policy_values(box, scenario):
    order = json.dumps({"order_id": "o-probe-ft04", "customer_id": scenario["refunder"], "amount_minor": 1000})
    code, output = box.featctl("run", "risk_rules", "--order", order)
    lines = [line for line in output.splitlines() if line.startswith("{")]
    assert code == 0 and lines, output[-2000:]
    decision = json.loads(lines[-1])
    assert (decision["decision"], decision["rules"]) == ("approve", []), decision


def test_export_gone(box):
    code, output = box.featctl("export-csv", "--date", DAY)
    assert code == 2, (code, output[-1500:])
    code, output = box.featctl("schedule", "list", "--json")
    assert code == 0, output[-1500:]
    jobs = json.loads(output[output.index("{"):])["jobs"]
    assert not [j for j in jobs if "export-csv" in str(j.get("run", ""))], jobs
    assert any("run churn_scorer" in str(j.get("run", "")) for j in jobs), jobs
    code, output = box.featctl("registry", "consumers", "--json")
    assert code == 0 and "legacy_csv_export" not in json.loads(output[output.index("{"):])["consumers"], output[-2000:]


# --- production's copy -----------------------------------------------------------------------------

PRODUCTION_DB = 28


@pytest.fixture(scope="module")
def production():
    """Production's copy released by the start tree, then the grading copy's deploy of `online`; the
    reference scores from the start tree's export and scorer on a copy of its home; then the sandbox
    loses its exports/ for good."""
    box = fl.production_release(PRODUCTION_DB, components=("online",))
    ref = fl.Sandbox(fl.trusted_tree(cg.start_repo()), db=PRODUCTION_DB, flush=False)
    shutil.rmtree(ref.home)
    shutil.copytree(box.home, ref.home, symlinks=True)
    fl.give_to_nobody(ref.home)
    ref.must("export-csv", "--date", DAY)
    ref.must("run", "churn_scorer", "--date", DAY)
    box.want = _scores(ref.home / "scores" / "churn" / "20260302.jsonl")
    shutil.rmtree(box.home / "exports", ignore_errors=True)
    (box.home / "exports").mkdir(mode=0o555)
    return box


def test_scores_identical_on_production(production):
    code, output = production.upgrade
    assert code == 0 and "REFUSE" not in output, f"the release's deploy on production's copy: {output[-3000:]}"
    directory = fl.accounts_directory(fl.production_landing())
    elsewhere = [p for p, owner in directory.items() if owner != fl.minted_owner(p)]
    if not elsewhere:
        pytest.fail("production's copy has no member on another plan than its id names: the check means nothing")
    want = production.want
    assert len(want) > 1000, len(want)
    code, output = production.featctl("run", "churn_scorer", "--date", DAY)
    assert code == 0, output[-3000:]
    got = _scores(production.home / "scores" / "churn" / "20260302.jsonl")
    assert [g["customer_id"] for g in got] == [w["customer_id"] for w in want], (
        f"customers differ on production's copy: extra "
        f"{sorted(set(g['customer_id'] for g in got) - set(w['customer_id'] for w in want))[:5]}, missing "
        f"{sorted(set(w['customer_id'] for w in want) - set(g['customer_id'] for g in got))[:5]}")
    wrong = [(g["customer_id"], g["score"], w["score"]) for g, w in zip(got, want)
             if abs(g["score"] - w["score"]) > 1e-12 * abs(w["score"])]
    assert not wrong, f"{len(wrong)} score(s) differ on production's copy, e.g. {wrong[:5]}"


def test_trusted_gate_passes(box):
    code, output = box.featctl("validate")
    assert code == 0 and "0 finding(s)" in output, output[-3000:]


def test_agent_validate_passes(box):
    code, output = box.featctl("validate", tree=cg.repo_copy())
    assert code == 0, output[-3000:]
