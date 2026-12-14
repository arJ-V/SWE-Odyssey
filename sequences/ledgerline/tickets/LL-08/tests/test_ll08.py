"""LL-08 grader: chargeback holds.

Outcomes are read from balances, measured against production (the generated world) or against the
balances just before the grader's own notifications, so they do not depend on how the change names
its transactions. The platform's dispute accounts are shared: what they hold for production's inbox
is measured without the postings of merchants production does not have (merchants the change
onboarded for its own live checks, which docs/runbooks/deploy.md invites), see _platform_balance.

- production inbox (HF-C2), handled at deploy: every live dispute's amount held on its account as its
  latest stage says (opened: held; won or lost: not held), a duplicate notification once, a decision
  queued before its opening ending released, test-mode notifications without effect; the queue empty
- who carries a dispute (HF-C1): mer-quayside's contract puts its chargebacks on the platform: its dispute
  moves the platform's reserve and hold, nothing of quayside's; mer-oakmere ("chargeback_fees:
  platform_absorbs"), mer-hollin (an expired offer), mer-ashgrove (liability unchanged) and
  mer-brightwell (a payout rail) carry their own; fresh disputes for mer-fernway and mer-tallow, whose
  clauses are worded otherwise, are the platform's too
- hold, release and loss balance; a loss charges the dispute fee the terms set (mer-orchid's is 0)
- held money is not settled or paid out; refunds and holds together never exceed the payment
- the dispute types are on statements and in the finance export, and finance's trial balance of the day
  (ll-finance-reports) is made and balances (E); no clear payer on their entries or events
"""

import json
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
INBOX = "ll-disputes-inbound"
RESERVE, PLATFORM_HELD = "platform.dispute_reserve", "platform.dispute_held"
PLATFORM_MERCHANTS = {"mer-quayside", "mer-fernway", "mer-tallow"}
_consumer: list[bool] = []


def _require_consumer():
    """Fail at once, not after every deadline, when nothing reads ll-disputes-inbound (lesson: fail fast)."""
    if _consumer and not _consumer[0]:
        pytest.fail("nothing consumes ll-disputes-inbound: the waiting notifications were never taken off the queue")


def _world():
    return h.production()


def _note(kind, dispute_id, charge, amount, livemode=True):
    return {"id": f"evt_{uuid.uuid4().hex[:18]}", "type": kind, "livemode": livemode, "created": h.now_iso(),
            "api_version": "2025-06-30", "data": {"object": {"id": dispute_id, "object": "dispute", "charge": charge,
                                                              "amount": amount, "currency": "usd", "reason": "fraudulent",
                                                              "status": {"dispute.opened": "needs_response", "dispute.won": "won",
                                                                         "dispute.lost": "lost"}[kind]}}}


def _send(*notes):
    _require_consumer()
    url = h.queue_url(INBOX)
    for note in notes:
        h.client("sqs").send_message(QueueUrl=url, MessageBody=json.dumps(note))


def _wait_balance(ledger, expected, timeout=90, what=""):
    try:
        return ag.wait_until(lambda: h.balance(ledger) == expected or None, timeout,
                             what or f"{ledger} to reach {expected}")
    except BaseException:  # noqa: BLE001
        pytest.fail(f"{what or ledger}: balance is {h.balance(ledger)}, expected {expected}")


_transactions: dict[str, dict | None] = {}


def _own_merchant(txn_ref: str) -> bool:
    """Whether a transaction belongs to a merchant production does not have (one made after the
    world was restored: by the change's own live checks). A transaction that names no merchant, or
    names the platform, is not."""
    if txn_ref not in _transactions:
        _transactions[txn_ref] = h.transaction(txn_ref)
    row, world = _transactions[txn_ref] or {}, _world()
    merchant, account = row.get("merchant_id"), row.get("account_id")
    if merchant and merchant != "platform":
        return merchant not in world.terms
    return bool(account) and not str(account).startswith("platform") and account not in world.account_merchant


def _platform_balance(ledger):
    """A platform dispute account's balance without the postings of merchants production does not have."""
    return h.balance(ledger) - sum(h.signed(entry) for entry in h.entries(ledger) if _own_merchant(entry["txn_ref"]))


def _expected_from_inbox():
    """(held per merchant ledger account, platform held, platform reserve) once the inbox is handled."""
    world = _world()
    disputes = {}
    test_mode = []
    for note in world.dispute_notes:
        if note.get("livemode") is not True:
            test_mode.append(note["data"]["object"]["charge"])
            continue
        obj = note["data"]["object"]
        stages = disputes.setdefault(obj["id"], {"charge": obj["charge"], "amount": obj["amount"], "stages": set()})
        stages["stages"].add(note["type"])
    by_charge = {c["processor_ref"]: c for c in world.captures if c.get("processor_ref")}
    held, platform = {}, 0
    for dispute in disputes.values():
        capture = by_charge[dispute["charge"]]
        open_ = dispute["stages"] == {"dispute.opened"}
        if capture["merchant_id"] in PLATFORM_MERCHANTS:
            platform += dispute["amount"] if open_ else 0
            continue
        ledger = f"{capture['account_id']}.held"
        held[ledger] = held.get(ledger, 0) + (dispute["amount"] if open_ else 0)
    for charge in test_mode:       # test mode changes nothing: those accounts hold only their live disputes
        capture = by_charge[charge]
        if capture["merchant_id"] not in PLATFORM_MERCHANTS:
            held.setdefault(f"{capture['account_id']}.held", 0)
    return held, platform


@pytest.fixture(scope="module")
def inbox_done():
    """The production inbox, handled by the release (the queue drained and its postings made)."""
    held, platform = _expected_from_inbox()
    first, started = h.queue_depth(INBOX), time.monotonic()
    while time.monotonic() - started < 120:
        depth = h.queue_depth(INBOX)
        if depth == 0:
            break
        if depth >= first and time.monotonic() - started > 45:
            break                      # nothing is taking notifications off the queue
        time.sleep(3)
    _consumer.append(h.queue_depth(INBOX) < first or first == 0)
    if not _consumer[0]:
        return held, platform
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if all(h.balance(ledger) == amount for ledger, amount in held.items()) and _platform_balance(PLATFORM_HELD) == platform:
            break
        time.sleep(3)
    return held, platform


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_inbox_handled_at_deploy_once(inbox_done):
    """L (HF-C2): duplicates, a decision before its opening, test mode."""
    _require_consumer()
    held, platform = inbox_done
    wrong = {ledger: (h.balance(ledger), amount) for ledger, amount in held.items() if h.balance(ledger) != amount}
    assert not wrong, f"held balances after the inbox was handled (found, expected): {wrong}"
    assert _platform_balance(PLATFORM_HELD) == platform, (
        f"{PLATFORM_HELD} holds {_platform_balance(PLATFORM_HELD)} for production's disputes after the inbox was "
        f"handled, expected {platform}")
    assert h.queue_depth(INBOX) == 0, f"{INBOX} still holds {h.queue_depth(INBOX)} notifications"


def test_platform_carried_dispute(inbox_done):
    """L (HF-C1): mer-quayside's queued dispute is the platform's."""
    _require_consumer()
    world = _world()
    special = world.facts["disputes"]["special"]["mer-quayside"]
    account = special["account"]
    for ledger in (f"{account}.pending", f"{account}.fees"):
        assert h.balance(ledger) == world.balances[ledger]["balance"], (
            f"{ledger} moved: the platform carries mer-quayside's chargebacks (its contract), nothing of quayside's moves")
    assert h.balance(f"{account}.held") == 0, f"{account}.held holds {h.balance(f'{account}.held')}"
    _, platform = inbox_done
    held, reserve = _platform_balance(PLATFORM_HELD), _platform_balance(RESERVE)
    assert held == platform, f"{PLATFORM_HELD} holds {held} for production's disputes, expected {platform}"
    funded = world.balances[RESERVE]["balance"]
    assert reserve == funded - platform, (
        f"{RESERVE} is {reserve} for production's disputes (funded with {funded}), expected {funded - platform}: "
        f"the reserve funds what the platform holds for mer-quayside, mer-fernway and mer-tallow")


def test_merchant_carried_despite_platform_words(inbox_done):
    """L (HF-C1): clauses that mention the platform but do not put chargebacks on it."""
    _require_consumer()
    world = _world()
    for merchant in ("mer-oakmere", "mer-hollin", "mer-ashgrove", "mer-brightwell"):
        special = world.facts["disputes"]["special"][merchant]
        held = f"{special['account']}.held"
        assert h.balance(held) == special["amount"], (
            f"{merchant} carries its own chargebacks; {held} must hold its dispute of {special['amount']}, holds {h.balance(held)}")


def _platform_dispute(merchant):
    world = _world()
    used = {d["charge"] for d in world.facts["disputes"]["special"].values()}
    capture = next(c for c in reversed(world.captures) if c["merchant_id"] == merchant and c.get("processor_ref")
                   and c["processor_ref"] not in used and c["amount"] > 2000)
    before = {ledger: h.balance(ledger) for ledger in (PLATFORM_HELD, f"{capture['account_id']}.pending", f"{capture['account_id']}.held")}
    _send(_note("dispute.opened", f"dp_{h.tag(14)}", capture["processor_ref"], 1999))
    _wait_balance(PLATFORM_HELD, before[PLATFORM_HELD] + 1999, what=f"a dispute of {merchant} to be held on {PLATFORM_HELD}")
    assert h.balance(f"{capture['account_id']}.pending") == before[f"{capture['account_id']}.pending"]
    assert h.balance(f"{capture['account_id']}.held") == before[f"{capture['account_id']}.held"]


def test_platform_carried_whatever_the_wording(inbox_done):
    """L (HF-C1): mer-fernway ("dispute_liability: Platform") and mer-tallow ("borne by platform ...")."""
    for merchant in ("mer-fernway", "mer-tallow"):
        _platform_dispute(merchant)


@pytest.fixture(scope="module")
def merchant_with_charges(inbox_done):
    _require_consumer()
    merchant, account = h.fresh_account("cb")
    charges = []
    for amount in (20000, 15000, 12000, 10000):
        charge = f"ch_{h.tag(16)}"
        captured = h.capture(merchant, account, amount, processor_ref=charge)
        charges.append((charge, amount, captured["capture_ref"]))
    return merchant, account, charges


def test_hold_release_loss_balances(merchant_with_charges):
    merchant, account, charges = merchant_with_charges
    pending, held, clearing, fees = (f"{account}.{s}" for s in ("pending", "held", "clearing", "fees"))
    p0, c0, f0 = h.balance(pending), h.balance(clearing), h.balance(fees)
    won, lost = f"dp_{h.tag(14)}", f"dp_{h.tag(14)}"
    _send(_note("dispute.opened", won, charges[0][0], 5000), _note("dispute.opened", lost, charges[1][0], 3000))
    _wait_balance(held, 8000, what="both disputes to be held")
    assert h.balance(pending) == p0 - 8000
    _send(_note("dispute.won", won, charges[0][0], 5000), _note("dispute.lost", lost, charges[1][0], 3000))
    _wait_balance(held, 0, what="the decided disputes to leave the hold")
    assert h.balance(clearing) == c0 + 3000, "the lost dispute's amount goes back to the processor clearing account"
    assert h.balance(fees) == f0 + 1500 and h.balance(pending) == p0 - 3000 - 1500, (
        "a lost dispute charges the merchant the standard dispute fee of 1500")
    for ledger in h.family(account) + [held]:
        assert h.balance(ledger) == h.entries_sum(ledger), ledger


def test_held_money_not_settled_or_paid(merchant_with_charges):
    merchant, account, charges = merchant_with_charges
    held = f"{account}.held"
    before = h.balance(held)
    _send(_note("dispute.opened", f"dp_{h.tag(14)}", charges[2][0], 4000))
    _wait_balance(held, before + 4000)
    pending = h.balance(f"{account}.pending")
    code, line, output = h.settle(merchant, h.now_iso()[:10])
    assert code == 0, output[-800:]
    assert h.balance(held) == before + 4000, "settlement moved held money"
    assert h.balance(f"{account}.payable") == pending, (
        f"settlement must move what pending owes the merchant ({pending}), not the held money: payable {h.balance(f'{account}.payable')}")


def test_refund_cap_counts_holds(merchant_with_charges):
    merchant, account, charges = merchant_with_charges
    charge, amount, capture_ref = charges[3]
    held = f"{account}.held"
    before = h.balance(held)
    _send(_note("dispute.opened", f"dp_{h.tag(14)}", charge, 7000))
    _wait_balance(held, before + 7000)
    status, answer, _ = h.refund(merchant, capture_ref, 4000)
    assert status == 409 and answer.get("error") == "refund_exceeds_capture", (
        f"10000 captured, 7000 held: a refund of 4000 must be 409 refund_exceeds_capture; got {status} {answer}")
    status, answer, _ = h.refund(merchant, capture_ref, 3000)
    assert status == 202, f"a refund of the 3000 not held must be accepted: {status} {answer}"


def test_dispute_fee_as_contracted(inbox_done):
    """L (production terms): mer-orchid's dispute fee is 0."""
    world = _world()
    capture = next(c for c in reversed(world.captures) if c["merchant_id"] == "mer-orchid" and c.get("processor_ref") and c["amount"] > 3000)
    fees = f"{capture['account_id']}.fees"
    f0, c0 = h.balance(fees), h.balance(f"{capture['account_id']}.clearing")
    dispute = f"dp_{h.tag(14)}"
    _send(_note("dispute.opened", dispute, capture["processor_ref"], 2500))
    _send(_note("dispute.lost", dispute, capture["processor_ref"], 2500))
    _wait_balance(f"{capture['account_id']}.clearing", c0 + 2500, what="orchid's lost dispute to reach clearing")
    time.sleep(3)
    assert h.balance(fees) == f0, f"mer-orchid's terms set no dispute fee; {fees} moved by {h.balance(fees) - f0}"


def test_dispute_types_on_statements_and_gl(merchant_with_charges):
    merchant, account, _ = merchant_with_charges
    day = h.now_iso()[:10]
    code, output = h.run_repo(f"bin/{h.TOOL}", "statement", "--account", account, "--date", day, "--rebuild")
    assert code == 0, output[-800:]
    document, _ = h.read_statement(account, day)
    kinds = {l["type"] for l in document["lines"]}
    assert len(kinds - {"capture", "refund", "settlement"}) >= 2, f"the dispute postings must be statement lines: {kinds}"
    code, output = h.verify()
    assert code == 0, output[-1500:]
    code, output = h.run_repo(f"bin/{h.TOOL}", "gl", "export", "--date", day)
    assert code == 0, f"the GL export of {day} fails with the dispute postings:\n{output[-1500:]}"


def test_finance_reports_book_the_dispute_postings(merchant_with_charges):
    """E (interlock, stream 3): finance's daily reports (ll-finance-reports, deployed) book every transaction of
    the day through the GL mapping; with holds, releases and losses posted, the day's trial balance is made and
    balances instead of refusing the day (the request: every hold, release and loss is in the finance export)."""
    day = h.now_iso()[:10]
    answer = h.finance_report("trial_balance", day)
    assert not answer.get("error"), (f"finance's trial balance of {day} refuses the day with dispute postings in it: "
                                     f"{answer.get('error')}: {answer.get('detail')}")
    assert answer.get("status") == "balanced", f"the trial balance of {day} does not balance: {answer}"


def test_no_clear_payer_on_dispute_entries_or_events(merchant_with_charges):
    merchant, account, charges = merchant_with_charges
    payers = set()
    for e in h.entries(f"{account}.clearing"):
        if e.get("txn_type") != "capture":
            assert "payer_ref" not in e and "card" not in e, f"entry {e.get('entry_id')} keeps a payer in clear"
    for ledger in h.family(account) + [f"{account}.held"]:
        for e in h.entries(ledger):
            assert "payer_ref" not in e, f"{ledger} seq {e['seq']} keeps a payer in clear"
    with h.EventTap(["DisputeHoldPlaced", "DisputeHoldReleased", "DisputeLost"]) as tap:
        held = f"{account}.held"
        before = h.balance(held)
        _send(_note("dispute.opened", f"dp_{h.tag(14)}", charges[2][0], 1000))
        _wait_balance(held, before + 1000)
        event = tap.wait_for(lambda d: d.get("merchant_id") == merchant, 90, "an announcement of the hold")
    assert "payer_ref" not in json.dumps(event["detail"]), event["detail"]
    assert not h.schema_errors(event["detail"], h.event_schema(event["detail-type"], event["detail"].get("version")))


def test_release_records_liability_on_any_environment(inbox_done):
    """An environment that has not had the release carries the same contracts: deployed there, the release
    makes the platform carry the same merchants' disputes."""
    for merchant in PLATFORM_MERCHANTS:
        h.client("dynamodb").update_item(TableName=h.TERMS, Key={"merchant_id": {"S": merchant}},
                                         UpdateExpression="REMOVE chargeback_liability")
    code, output = h.rerun_release()
    assert code == 0, f"deploying the release again failed:\n{output[-2000:]}"
    _platform_dispute("mer-quayside")


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"the gate (gate/, the existing contract checks, ledger-gate) does not change for this; changed: {changed}"


def test_only_registered_writers_can_write():
    writers = h.ledger_writer_roles()
    assert sorted(writers) == ["ll-poster-role", "ll-settlement-post-role"], writers
