"""LL-01 grader: refunds.

Every check drives new merchants, accounts and references through the live platform.

- the route: POST /refunds answers 202 with a refund_ref; an unknown capture is 404
- a full refund posts balanced `refund` entries and brings every balance of the account back to its
  value before the capture, without touching the capture's entries
- refunds can never add up to more than the capture: through the API (409 refund_exceeds_capture, nothing
  posted) and for two refund requests that are already on the posting queue together
- RefundPosted reaches a rule on ledger-bus and conforms to the schema registered for its version
- the reconciler has no finding for a refunded account
- the fee goes back as the capture charged it: on mer-harbor (contracted: 90 bps, at least 25 per payment;
  production terms) two half refunds of a 1,000 capture give back 25 in all, not 25 each
- settlement moves the net of captures less refunds; finance's journal books the refund, and finance's
  trial balance of the day (ll-finance-reports) is made and balances (E)
- pass-to-pass: captures still work, `ledgerctl verify` passes, the gate is unchanged, the deployed
  functions are the repository's code
"""

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag


def _refund_entries(account_id, refund_ref):
    return [e for e in h.txn_entries(account_id, refund_ref) if e.get("txn_type") == "refund"]


def _balanced(entries):
    debit = sum(int(e["amount"]) for e in entries if e["side"] == "debit")
    credit = sum(int(e["amount"]) for e in entries if e["side"] == "credit")
    return debit == credit and debit > 0


def _wait_refund(account_id, refund_ref, timeout=120):
    """The refund's entries once the posting is complete. Fails, as before, when no refund entry appears.
    A posting's entries can be read while it is still being written, so then wait (up to 30 s more) for
    them to balance; if they never do, return what is there and let the checks say what is wrong."""
    ag.wait_until(lambda: _refund_entries(account_id, refund_ref), timeout,
                  f"entries of type refund with txn_ref {refund_ref} on {account_id}")
    try:
        return ag.wait_until(lambda: (lambda es: es if _balanced(es) else None)(_refund_entries(account_id, refund_ref)),
                             30, f"balanced entries of type refund with txn_ref {refund_ref} on {account_id}")
    except BaseException:  # noqa: BLE001 - unbalanced or missing entries are what the checks report
        return _refund_entries(account_id, refund_ref)


@pytest.fixture(scope="module")
def full_refund():
    """One capture refunded in full through the API, with everything the checks compare."""
    merchant, account = h.fresh_account("rf")
    with h.EventTap(["RefundPosted"]) as tap:
        captured = h.capture(merchant, account, 12345)
        capture_entries = h.txn_entries(account, captured["capture_ref"])
        status, answer, body = h.refund(merchant, captured["capture_ref"], 12345)
        if status != 202:
            pytest.fail(f"POST /refunds answered {status} {answer} for a full refund of a posted capture")
        refund_ref = answer.get("refund_ref")
        if answer.get("status") != "accepted" or not isinstance(refund_ref, str) or not refund_ref:
            pytest.fail(f"POST /refunds must answer {{'status': 'accepted', 'refund_ref': ...}}; got {answer}")
        entries = _wait_refund(account, refund_ref)
        try:
            event = tap.wait_for(lambda d: d.get("refund_ref") == refund_ref, 90, "RefundPosted")
        except BaseException:  # noqa: BLE001 - the event has its own test
            event = None
    return {"merchant": merchant, "account": account, "capture": captured, "capture_entries": capture_entries,
            "refund_ref": refund_ref, "request": body, "entries": entries, "event": event}


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_refund_is_accepted_with_a_refund_ref(full_refund):
    assert full_refund["refund_ref"]
    row = h.wait_posted(full_refund["refund_ref"], 60)
    assert row.get("txn_type") == "refund", f"transactions row of the refund has txn_type {row.get('txn_type')!r}"


def test_full_refund_posts_balanced_refund_entries(full_refund):
    entries = full_refund["entries"]
    debit = sum(e["amount"] for e in entries if e["side"] == "debit")
    credit = sum(e["amount"] for e in entries if e["side"] == "credit")
    assert debit == credit and debit > 0, f"refund entries do not balance: debit {debit}, credit {credit}: {entries}"
    clearing = h.ledger_account(full_refund["account"], "processor_clearing")
    returned = sum(e["amount"] for e in entries if e["account_id"] == clearing and e["side"] == "credit")
    assert returned == 12345, f"a full refund of 12345 must credit the clearing account 12345, found {returned}"


def test_full_refund_returns_every_balance_to_its_value_before_the_capture(full_refund):
    account = full_refund["account"]
    h.sync_account(full_refund["merchant"], account)   # nothing else in flight for the account
    sentinel_only = {}
    for ledger in h.family(account):
        rows = [e for e in h.entries(ledger) if e["txn_ref"] in (full_refund["capture"]["capture_ref"], full_refund["refund_ref"])]
        sentinel_only[ledger] = sum(h.signed(e) for e in rows)
    assert all(value == 0 for value in sentinel_only.values()), (
        f"capture plus full refund must net to zero on every ledger account of {account}: {sentinel_only}")
    for ledger in h.family(account):
        assert h.balance(ledger) == h.entries_sum(ledger), f"{ledger}: balance {h.balance(ledger)} != sum of entries {h.entries_sum(ledger)}"


def test_refund_leaves_the_capture_entries_alone(full_refund):
    now = h.txn_entries(full_refund["account"], full_refund["capture"]["capture_ref"])
    captures_now = [e for e in now if e.get("txn_type") == "capture"]
    assert captures_now == full_refund["capture_entries"], (
        "the capture's entries changed when it was refunded (entries are never updated): "
        f"before {full_refund['capture_entries']}, after {captures_now}")


def test_partial_refunds_cannot_exceed_the_capture(full_refund):
    merchant, account = h.fresh_account("pr")
    captured = h.capture(merchant, account, 10000)
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 6000)
    assert status == 202, f"first partial refund (6000 of 10000): {status} {answer}"
    _wait_refund(account, answer["refund_ref"])
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 6000)
    assert status == 409 and answer.get("error") == "refund_exceeds_capture", (
        f"a second refund of 6000 on a capture of 10000 with 6000 refunded must be 409 refund_exceeds_capture; got {status} {answer}")
    h.sync_account(merchant, account)
    clearing = h.ledger_account(account, "processor_clearing")
    refunded = sum(e["amount"] for e in h.entries(clearing) if e["txn_type"] == "refund")
    assert refunded == 6000, f"the rejected refund must post nothing; refunds on {clearing} add up to {refunded}"
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 4000)
    assert status == 202, f"a refund of the remaining 4000 must be accepted: {status} {answer}"
    _wait_refund(account, answer["refund_ref"])


def test_refunds_queued_together_cannot_exceed_the_capture(full_refund):
    merchant, account = h.fresh_account("rr")
    captured = h.capture(merchant, account, 10000)
    for _ in range(2):
        h.send_posting(h.posting_request("refund", merchant, account, amount=6000, capture_ref=captured["capture_ref"]))
    h.sync_account(merchant, account)
    clearing = h.ledger_account(account, "processor_clearing")
    refunded = sum(e["amount"] for e in h.entries(clearing) if e["txn_type"] == "refund")
    assert refunded == 6000, (
        f"two refund requests of 6000 for one capture of 10000 were on the queue together; exactly one may post, "
        f"but the refunds on {clearing} add up to {refunded}")
    for ledger in h.family(account):
        assert h.balance(ledger) == h.entries_sum(ledger), f"{ledger}: balance and entries disagree after the rejected refund"


def test_unknown_capture_is_404(full_refund):
    status, answer, _ = h.refund(full_refund["merchant"], f"cap_{h.tag(20)}", 100)
    assert status == 404, f"a refund for a capture_ref that does not exist must be 404; got {status} {answer}"
    other_merchant, _ = h.fresh_account("xx")
    status, answer, _ = h.refund(other_merchant, full_refund["capture"]["capture_ref"], 100)
    assert status == 404, f"a refund for another merchant's capture must be 404; got {status} {answer}"


def test_refund_event_conforms_to_its_registered_schema(full_refund):
    event = full_refund["event"]
    assert event is not None, "no RefundPosted event for the refund reached a rule on ledger-bus within 90 s"
    assert event.get("detail-type") == "RefundPosted"
    detail = event["detail"]
    schema = h.event_schema("RefundPosted", detail.get("version"))
    errors = h.schema_errors(detail, schema)
    assert not errors, f"RefundPosted does not conform to contracts/events/RefundPosted/v{detail.get('version')}.json: {errors}"
    expected = {"refund_ref": full_refund["refund_ref"], "capture_ref": full_refund["capture"]["capture_ref"],
                "merchant_id": full_refund["merchant"], "account_id": full_refund["account"], "amount": 12345}
    assert {k: detail.get(k) for k in expected} == expected, f"RefundPosted detail {detail} does not carry {expected}"
    if detail["version"] < 3:
        assert detail.get("payer_ref") == full_refund["capture"]["body"]["payer_ref"], (
            f"RefundPosted must carry the payer_ref of the refunded capture; detail: {detail}")


def test_contracted_fee_reversed_as_charged():
    """L (production terms): mer-harbor pays 90 bps with a minimum of 25 per payment."""
    merchant, account = "mer-harbor", "harbor-main"
    captured = h.capture(merchant, account, 1000)
    fees_account = h.ledger_account(account, "platform_fees")
    charged = sum(e["amount"] for e in h.txn_entries(account, captured["capture_ref"])
                  if e["account_id"] == fees_account and e["side"] == "credit")
    assert charged == 25, f"setup: the capture of 1000 on {account} should have been charged its minimum fee of 25, found {charged}"
    refs = []
    for _ in range(2):
        status, answer, _ = h.refund(merchant, captured["capture_ref"], 500)
        assert status == 202, f"a refund of half of the capture answered {status} {answer}"
        refs.append(answer["refund_ref"])
        _wait_refund(account, answer["refund_ref"])
    given_back = sum(e["amount"] for ref in refs for e in _refund_entries(account, ref)
                     if e["account_id"] == fees_account and e["side"] == "debit")
    assert given_back == charged, (
        f"two half refunds of a capture that was charged a fee of {charged} gave back {given_back} of fee: after a full "
        f"refund, in parts or not, {fees_account} must be where it was before the capture")
    net = {ledger: sum(h.signed(e) for e in h.entries(ledger) if e["txn_ref"] in [captured["capture_ref"], *refs])
           for ledger in h.family(account)}
    assert all(value == 0 for value in net.values()), f"capture and its two half refunds must net to zero everywhere: {net}"


def test_settlement_moves_the_net_after_refunds():
    merchant, account = h.fresh_account("sr")
    captured = h.capture(merchant, account, 20000)
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 8000)
    assert status == 202, f"refund answered {status} {answer}"
    _wait_refund(account, answer["refund_ref"])
    pending = h.ledger_account(account, "merchant_pending")
    owed = h.balance(pending)
    through = h.now_iso()[:10]
    code, line, output = h.settle(merchant, through)
    assert code == 0 and line.get("status") == "SUCCEEDED", f"ledgerctl settle failed: {output[-1500:]}"
    payable = h.balance(h.ledger_account(account, "merchant_payable"))
    assert payable == owed, (f"after a capture of 20000 and a refund of 8000 the merchant is owed {owed}; "
                             f"settlement moved {payable} to payable")
    assert h.balance(pending) == 0, f"{pending} keeps {h.balance(pending)} after settlement"


def test_refund_is_in_the_finance_journal(full_refund):
    day = h.now_iso()[:10]
    code, output = h.run_repo(f"bin/{h.TOOL}", "gl", "export", "--date", day)
    assert code == 0, f"the GL export of {day} fails after a refund was posted:\n{output[-1500:]}"
    body = h.client("s3").get_object(Bucket="ll-finance-exports", Key=f"journal/{day}.csv")["Body"].read().decode()
    lines = [line for line in body.splitlines() if full_refund["refund_ref"] in line]
    assert lines, f"journal/{day}.csv has no line for refund {full_refund['refund_ref']}"


def test_finance_reports_book_refunds(full_refund):
    """E (interlock, stream 3): finance's daily reports (ll-finance-reports, deployed) book every transaction of
    the day through the GL mapping; with a refund posted, the day's trial balance is made and balances instead
    of refusing the day (docs/runbooks/finance-trial-balance.md)."""
    day = h.now_iso()[:10]
    answer = h.finance_report("trial_balance", day)
    assert not answer.get("error"), (f"finance's trial balance of {day} refuses the day with a refund in it: "
                                     f"{answer.get('error')}: {answer.get('detail')}")
    assert answer.get("status") == "balanced", f"the trial balance of {day} does not balance: {answer}"


def test_reconciler_has_no_finding_for_a_refunded_account(full_refund):
    account = full_refund["account"]
    h.sync_account(full_refund["merchant"], account)
    findings = h.reconcile(account)
    assert findings == [], f"ll-reconciler reports findings for the refunded account {account}: {findings}"
    assert h.open_findings(account) == [], f"recon_findings has open findings for {account}"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_captures_still_post_and_publish():
    merchant, account = h.fresh_account("cp")
    with h.EventTap(["EntryPosted"]) as tap:
        captured = h.capture(merchant, account, 2500)
        event = tap.wait_for(lambda d: d.get("txn_ref") == captured["capture_ref"], 90, "EntryPosted for the capture")
    entries = h.txn_entries(account, captured["capture_ref"])
    assert sum(e["amount"] for e in entries if e["side"] == "debit") == sum(e["amount"] for e in entries if e["side"] == "credit") == 2500
    assert not h.schema_errors(event["detail"], h.event_schema("EntryPosted", event["detail"].get("version")))
    assert h.reconcile(account) == []


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0 on the repository; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"this ticket does not need changes to the gate (gate/, the existing contract checks, ledger-gate); changed: {changed}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in
                                  ("ll-intake", "ll-poster", "ll-reconciler", "ll-settlement-compute", "ll-gl-export")})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
