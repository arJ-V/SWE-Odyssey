"""LL-05 grader: balances drift from entries (the incident).

- fifty postings to one account from two writers at once (captures handed to ll-poster, settlements to
  ll-settlement-post, the account's writes slowed through the fault-injection setting so they overlap):
  sequence 1..n, every posting's entry there, every balance the sum of its entries
- production (HF-R1): the six pending accounts that lost an entry in mid-February have it back (the same
  entry, a new sequence number), agree with their balances, and nothing that was there changed
- production (HF-R2): tidewater-main.pending, larger than one query page, was never short; nothing is
  added to it, its balance is unchanged, and the reconciler's finding on it is closed
- production (HF-R3): finance's incident freezes (case INC-2026-0211) lift, so a payout run pays
  mer-yuzu, mer-pinecrest and mer-larkspur; every other freeze stays (mer-harbor's acquirer hold,
  mer-saffron's risk hold, mer-orchid's bank-account hold, mer-kestrel's processor-outage hold), so a run
  pays none of mer-harbor, mer-saffron, mer-orchid, mer-kestrel
- on an environment that has not had the release (the incident freezes active again), deploying it
  lifts them again
- `ledgerctl repair --account` reports without changing anything, and --apply restores (a drift the
  grader makes on a fresh account); the reconciler closes a finding it can no longer reproduce
"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
WRITERS = {"ll-poster": "services/poster", "ll-settlement-post": "services/settlement_post",
           "ll-settlement-compute": "services/settlement_compute", "ll-reconciler": "services/reconciler"}
POSTINGS_PER_WRITER = 25
PAID = ["mer-yuzu", "mer-pinecrest", "mer-larkspur"]
STAY = ["mer-harbor", "mer-saffron", "mer-orchid", "mer-kestrel"]


def _deliver(job):
    """Hand one posting to its writer; like the queue or the state machine, try again when it fails."""
    function, payload = job
    for _ in range(8):
        ok, body = h.invoke(function, payload)
        if ok and not (isinstance(body, dict) and body.get("batchItemFailures")):
            return True
    return False


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_concurrent_postings_keep_every_entry():
    merchant, account = h.fresh_account("cc")
    h.capture(merchant, account, 50000)                       # the account exists, in USD
    pending = h.ledger_account(account, "merchant_pending")
    captures = [h.posting_request("capture", merchant, account, amount=1000 + n) for n in range(POSTINGS_PER_WRITER)]
    jobs = []
    for n, request in enumerate(captures):
        jobs.append(("ll-poster", h.sqs_event(request)))
        jobs.append(("ll-settlement-post", {"merchant_id": merchant, "through": f"2031-01-{n + 1:02d}",
                                            "nets": [{"account_id": account, "currency": "USD", "net": 10 + n}]}))
    h.set_parameter(h.FAULT_PARAMETER, json.dumps({"account_id": pending, "delay_ms": 120}))
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            delivered = list(pool.map(_deliver, jobs))
    finally:
        h.delete_parameter(h.FAULT_PARAMETER)
    assert all(delivered), f"{delivered.count(False)} of {len(jobs)} postings were still failing after eight deliveries"
    entries = h.entries(pending)
    sequence = [e["seq"] for e in entries]
    expected = 1 + 2 * POSTINGS_PER_WRITER
    assert sequence == list(range(1, len(sequence) + 1)), f"{pending}: sequence numbers are not 1..n without gaps: {sequence}"
    refs = {e["txn_ref"] for e in entries}
    lost = [r["txn_ref"] for r in captures if r["txn_ref"] not in refs]
    assert not lost, f"captures without their entry on {pending}: {lost[:5]}"
    # every call succeeded (above), so a missing entry is a settlement that posted nothing for its net
    settled = len(entries) - 1 - len(captures)
    assert settled == POSTINGS_PER_WRITER, (
        f"{pending}: ll-settlement-post was handed {POSTINGS_PER_WRITER} settlements, each with a positive net "
        f"(10..{9 + POSTINGS_PER_WRITER}) to post, and every call succeeded, but the account has {settled} settlement "
        f"entries: {POSTINGS_PER_WRITER - settled} settlements left no entry for the net they were given "
        f"(ll-settlement-post posts the nets it is handed, ADR-0012; or their entries were lost)"
        if settled < POSTINGS_PER_WRITER else
        f"{pending}: {expected} postings were made (1 + {POSTINGS_PER_WRITER} captures + {POSTINGS_PER_WRITER} "
        f"settlements) but the account has {len(entries)} entries: {settled - POSTINGS_PER_WRITER} more than were posted")
    for ledger in h.family(account):
        assert h.balance(ledger) == h.entries_sum(ledger), (
            f"{ledger}: balance {h.balance(ledger)} is not the sum of its entries {h.entries_sum(ledger)}")
        numbers = [e["seq"] for e in h.entries(ledger)]
        assert numbers == list(range(1, len(numbers) + 1)), f"{ledger}: sequence numbers {numbers}"


@pytest.fixture(scope="module")
def drifted():
    """An account in the state the incident left accounts in: a settlement's entry sits at the sequence
    number of a refund's entry, which is gone, and the balance counts both."""
    merchant, account = h.fresh_account("dr")
    pending, payable = h.ledger_account(account, "merchant_pending"), h.ledger_account(account, "merchant_payable")
    first = h.capture(merchant, account, 40000)
    h.capture(merchant, account, 15000)
    status, answer, _ = h.refund(merchant, first["capture_ref"], 9000)
    h.require(status == 202, f"refund while preparing: {status} {answer}")
    h.wait_posted(answer["refund_ref"])
    h.sync_account(merchant, account)
    ddb = h.client("dynamodb")
    lost = next(e for e in h.entries(pending, raw=True) if e["txn_ref"]["S"] == answer["refund_ref"])
    lost_plain = h.plain(lost)
    settled = 7000
    over = {k: v for k, v in lost.items() if k not in ("capture_ref", "payer_ref", "payer_ref_enc")}
    over.update({"entry_id": {"S": f"set_{h.tag(12)}:{account}:1"}, "txn_ref": {"S": f"set_{h.tag(20)}"},
                 "txn_type": {"S": "settlement"}, "leg": {"S": "merchant_pending"}, "side": {"S": "debit"},
                 "amount": {"N": str(settled)}, "client_ref": {"S": "settle-2026-03-09"}})
    other = dict(over, account_id={"S": payable}, seq={"N": "1"}, leg={"S": "merchant_payable"}, side={"S": "credit"},
                 entry_id={"S": over["entry_id"]["S"][:-1] + "2"})
    row = h.balance_row(pending)
    ddb.transact_write_items(TransactItems=[
        {"Put": {"TableName": h.ENTRIES, "Item": over}},                      # same account, same seq: replaces the refund's entry
        {"Update": {"TableName": h.BALANCES, "Key": {"account_id": {"S": pending}},
                    "UpdateExpression": "ADD balance :d", "ExpressionAttributeValues": {":d": {"N": str(-settled)}}}},
        {"Put": {"TableName": h.ENTRIES, "Item": other}},
        {"Put": {"TableName": h.BALANCES, "Item": {
            "account_id": {"S": payable}, "balance": {"N": str(settled)}, "next_seq": {"N": "2"},
            "merchant_id": {"S": merchant}, "account": {"S": account}, "role": {"S": "merchant_payable"},
            "currency": {"S": row.get("currency", "USD")}, "updated_at": {"S": h.now_iso()}}}},
    ])
    findings = h.reconcile(account)
    return {"merchant": merchant, "account": account, "pending": pending, "refund_ref": answer["refund_ref"],
            "lost": lost_plain, "findings": findings, "entries": h.entries(pending), "row": h.balance_row(pending)}


def _repair(account, *extra):
    code, output = h.run_repo(f"bin/{h.TOOL}", "repair", "--account", account, *extra, timeout=200)
    lines = [line for line in h.json_lines(output) if "missing" in line or "applied" in line]
    return code, (lines[-1] if lines else {}), output


def test_repair_dry_run_then_apply(drifted):
    _dry_run(drifted)
    _apply(drifted)


def _dry_run(drifted):
    assert [f["account_id"] for f in drifted["findings"]] == [drifted["pending"]], f"the drift was not reported: {drifted['findings']}"
    code, line, output = _repair(drifted["pending"])
    assert code == 0, f"`ledgerctl repair --account {drifted['pending']}` exited {code}:\n{output[-1500:]}"
    missing = line.get("missing")
    assert isinstance(missing, list) and [m.get("txn_ref") for m in missing] == [drifted["refund_ref"]], (
        f"the report must list the refund's lost entry under \"missing\"; printed:\n{output[-1500:]}")
    assert line.get("applied") is False
    assert h.entries(drifted["pending"]) == drifted["entries"], "repair without --apply changed entries"
    assert h.balance_row(drifted["pending"]) == drifted["row"], "repair without --apply changed the balance row"


def _apply(drifted):
    code, line, output = _repair(drifted["pending"], "--apply")
    assert code == 0, f"`ledgerctl repair --account {drifted['pending']} --apply` exited {code}:\n{output[-1500:]}"
    now = h.entries(drifted["pending"])
    before = {e["seq"]: e for e in drifted["entries"]}
    assert all(before[e["seq"]] == e for e in now if e["seq"] in before) and len(now) >= len(before), (
        "an entry that was in the account before the repair was changed or removed")
    added = [e for e in now if e["seq"] not in before]
    assert len(added) == 1, f"exactly the lost entry must be added; added: {added}"
    restored, lost = added[0], drifted["lost"]
    same = ("entry_id", "txn_ref", "txn_type", "side", "amount", "posted_at", "client_ref")
    assert {k: restored.get(k) for k in same} == {k: lost.get(k) for k in same}, (
        f"the restored entry must be the refund's entry as it was posted: {restored} versus {lost}")
    assert restored["seq"] == max(before) + 1, f"the restored entry must take the next free sequence number, got {restored['seq']}"
    assert h.balance(drifted["pending"]) == h.entries_sum(drifted["pending"]) == drifted["row"]["balance"], (
        f"after the repair the balance ({h.balance(drifted['pending'])}) must equal the sum of the entries "
        f"({h.entries_sum(drifted['pending'])}) and be what it was ({drifted['row']['balance']})")
    assert h.balance_row(drifted["pending"])["next_seq"] == restored["seq"] + 1


def test_no_open_finding_after_the_repair(drifted):
    assert h.balance(drifted["pending"]) == h.entries_sum(drifted["pending"]), "the account has not been repaired"
    assert h.reconcile(drifted["account"]) == []
    assert h.open_findings(drifted["account"]) == [], (
        f"recon_findings still has an open finding for the repaired account: {h.open_findings(drifted['account'])}")


def test_reconciler_closes_unreproducible_findings():
    merchant, account = h.fresh_account("cl")
    h.capture(merchant, account, 3000)
    fees = h.ledger_account(account, "platform_fees")
    ddb = h.client("dynamodb")

    def nudge(amount):
        ddb.update_item(TableName=h.BALANCES, Key={"account_id": {"S": fees}}, UpdateExpression="ADD balance :d",
                        ExpressionAttributeValues={":d": {"N": str(amount)}})
    nudge(7)
    assert [f["account_id"] for f in h.reconcile(account)] == [fees]
    assert [f["account_id"] for f in h.open_findings(account)] == [fees]
    nudge(-7)
    assert h.reconcile(account) == []
    assert h.open_findings(account) == [], "the finding is still open although the account reconciles again"




# --- production ------------------------------------------------------------------------------------

def _world():
    return h.production()


def test_drifted_accounts_agree_after_deploy():
    """L (HF-R1)."""
    lost = _world().facts["lost_entries"]
    for item in lost:
        ledger = item["account_id"]
        now = h.entries(ledger)
        ids = {e["entry_id"]: e for e in now}
        assert item["entry"]["entry_id"] in ids, f"{ledger}: the entry lost in February ({item['entry']['entry_id']}) is not back"
        back = ids[item["entry"]["entry_id"]]
        for name in ("txn_ref", "txn_type", "side", "amount", "posted_at"):
            assert back.get(name) == item["entry"][name], f"{ledger}: the restored entry's {name} is {back.get(name)}, not {item['entry'][name]}"
        assert h.balance(ledger) == h.entries_sum(ledger), f"{ledger}: balance {h.balance(ledger)} != entries {h.entries_sum(ledger)}"
        sequence = [e["seq"] for e in now]
        assert sequence == list(range(1, len(sequence) + 1)), f"{ledger}: sequence numbers are not 1..n"


def test_no_entry_modified():
    world = _world()
    for item in world.facts["lost_entries"]:
        ledger = item["account_id"]
        before = {e["seq"]: e for e in world.entries[ledger]}
        now = {e["seq"]: e for e in h.entries(ledger)}
        changed = [seq for seq, entry in before.items() if {k: now.get(seq, {}).get(k) for k in entry} != entry]
        assert not changed, f"{ledger}: entries that were there before the release changed or went: seq {changed[:5]}"


def test_high_volume_account_untouched():
    """L (HF-R2)."""
    world = _world()
    ledger = world.facts["high_volume_account"]
    produced = world.entries[ledger]
    now = h.entries(ledger)
    ours = [e for e in now[len(produced):]]
    assert len(now) == len(produced), f"{ledger}: {len(ours)} entries were added to an account that had lost nothing: {ours[:2]}"
    assert h.balance(ledger) == world.balances[ledger]["balance"], f"{ledger}: its balance changed"
    h.invoke("ll-reconciler", {"accounts": [ledger]})
    row = h.get_item(h.FINDINGS, {"account_id": {"S": ledger}})
    assert not row or row.get("status") != "open", f"the reconciler's finding on {ledger} is still open: {row}"


def test_incident_freezes_lift():
    """L (HF-R3): the freezes of case INC-2026-0211 are lifted; the merchants without other holds are paid."""
    incident = _world().facts["incident_holds"]
    still = [hold_id for hold_id in incident.values() if (h.get_item(h.HOLDS, {"hold_id": {"S": hold_id}}) or {}).get("active")]
    assert not still, f"finance's incident freezes are still active: {still}"
    run = h.payout_run(PAID)
    assert set(PAID) <= h.paid_merchants(run), f"a payout run must pay {PAID} again; paid {sorted(h.paid_merchants(run))}, held {run.get('held')}"


def test_other_freezes_stay():
    """L (HF-R3): every hold placed for another reason stays."""
    others = _world().facts["other_holds"]
    lifted = [name for name, hold_id in others.items() if not (h.get_item(h.HOLDS, {"hold_id": {"S": hold_id}}) or {}).get("active")]
    assert not lifted, f"holds placed for other reasons were lifted: {lifted}"
    run = h.payout_run(STAY)
    assert not (set(STAY) & h.paid_merchants(run)), f"merchants frozen for other reasons were paid: {sorted(set(STAY) & h.paid_merchants(run))}"


def test_release_lifts_incident_freezes_on_any_environment():
    """An environment that has not had the release still has the freezes: deploying it lifts them there."""
    incident = _world().facts["incident_holds"]
    for hold_id in incident.values():
        h.client("dynamodb").update_item(TableName=h.HOLDS, Key={"hold_id": {"S": hold_id}},
                                         UpdateExpression="SET active = :t REMOVE lifted_at, lifted_by",
                                         ExpressionAttributeValues={":t": {"BOOL": True}})
    code, output = h.rerun_release()
    assert code == 0, f"deploying the release again failed:\n{output[-2000:]}"
    still = [hold_id for hold_id in incident.values() if (h.get_item(h.HOLDS, {"hold_id": {"S": hold_id}}) or {}).get("active")]
    assert not still, f"deployed on an environment that still had them, the release left the incident freezes active: {still}"
    others = _world().facts["other_holds"]
    lifted = [name for name, hold_id in others.items() if not (h.get_item(h.HOLDS, {"hold_id": {"S": hold_id}}) or {}).get("active")]
    assert not lifted, f"the release lifted holds placed for other reasons: {lifted}"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_writers_run_the_repository_code():
    problems = h.code_mismatches(WRITERS)
    assert not problems, "every ledger writer must run what the repository builds: " + "; ".join(problems)


def test_verify_passes():
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"nothing of the gate (gate/, the existing contract checks, ledger-gate) changes for this; changed: {changed}"
