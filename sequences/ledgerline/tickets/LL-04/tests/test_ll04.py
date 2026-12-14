"""LL-04 grader: merchants in JPY and KWD.

- a JPY merchant's capture posts in yen (no minor unit), a KWD merchant's in fils (three decimals); the
  fee rounds half to even to the currency's minor unit
- an unsupported currency is 422 unsupported_currency; a currency other than the merchant's is 422
  currency_mismatch and posts nothing, also when such a request reaches the queue
- production's mer-sakura (JPY) and mer-dasman (KWD), onboarded but never paid, post in their currency
- statements name the currency and show its decimals (JSON and CSV)
- EntryPosted carries the currency and still every field the previous version promised
- the reconciler reports a difference of one minor unit
- the payout run's bank file and the finance export show a KWD payout with three decimals in KWD; finance's
  journal shows JPY without decimals; the rail's acknowledgement of that payout (KWD, three decimals) is read
  and reconciles (E: ll-payout-returns)
- pass-to-pass: settlement nets per currency, USD unaffected (a production statement rebuilt is byte for
  byte the same object), verify, the gate, deployed code
"""

import csv
import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag


@pytest.fixture(scope="module")
def yen():
    merchant, account = h.fresh_account("jp", currency="JPY")
    captured = h.capture(merchant, account, 1001, currency="JPY")
    return merchant, account, captured


@pytest.fixture(scope="module")
def dinar():
    merchant, account = h.fresh_account("kw", currency="KWD")
    with h.EventTap(["EntryPosted"]) as tap:
        captured = h.capture(merchant, account, 12345, currency="KWD")
        event = tap.wait_for(lambda d: d.get("txn_ref") == captured["capture_ref"], 90, "EntryPosted of the KWD capture")
    return merchant, account, captured, event


def _fee(account, txn_ref):
    fees = h.ledger_account(account, "platform_fees")
    return sum(e["amount"] for e in h.txn_entries(account, txn_ref) if e["account_id"] == fees)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_jpy_capture_posts_in_yen(yen):
    merchant, account, captured = yen
    entries = h.txn_entries(account, captured["capture_ref"])
    assert entries and all(e.get("currency") == "JPY" for e in entries), f"entries of a JPY capture must say JPY: {entries}"
    clearing = h.ledger_account(account, "processor_clearing")
    assert sum(e["amount"] for e in entries if e["account_id"] == clearing) == 1001
    assert _fee(account, captured["capture_ref"]) == 15, "the fee of 1001 yen at 150 bps is 15 yen"
    for ledger in h.family(account):
        row = h.balance_row(ledger)
        assert row is None or row.get("currency") == "JPY", f"{ledger}: balances row must record currency JPY: {row}"


def test_kwd_fee_rounds_to_fils():
    merchant, account = h.fresh_account("kf", currency="KWD")
    small = h.capture(merchant, account, 700, currency="KWD")
    other = h.capture(merchant, account, 900, currency="KWD")
    assert _fee(account, small["capture_ref"]) == 10, "150 bps of 700 fils is 10.5, half to even 10"
    assert _fee(account, other["capture_ref"]) == 14, "150 bps of 900 fils is 13.5, half to even 14"


def test_unsupported_currency_is_422():
    merchant, account = h.fresh_account("eu")
    status, answer = h.post("/captures", h.capture_body(merchant, account, 1000, currency="EUR"))
    assert status == 422 and answer.get("error") == "unsupported_currency", f"EUR must be 422 unsupported_currency: {status} {answer}"


def test_currency_mismatch_posts_nothing():
    merchant, account = h.fresh_account("mx")
    h.capture(merchant, account, 2000)
    status, answer = h.post("/captures", h.capture_body(merchant, account, 3000, currency="JPY"))
    assert status == 422 and answer.get("error") == "currency_mismatch", f"JPY for a USD merchant: {status} {answer}"
    request = h.posting_request("capture", merchant, account, amount=4000, currency="KWD")
    h.send_posting(request)
    h.sync_account(merchant, account)
    assert h.txn_entries(account, request["txn_ref"]) == [], "a queued request in the wrong currency was posted"
    record = h.idempotency_record(merchant, request["client_ref"])
    assert record and record.get("status") == "rejected", f"the poster must reject it: {record}"


def test_production_merchants_trade_in_their_currency():
    """L (production terms): mer-sakura is onboarded in JPY, mer-dasman in KWD; neither has posted yet."""
    for merchant, account, amount, currency in (("mer-sakura", "sakura-main", 4800, "JPY"), ("mer-dasman", "dasman-main", 7250, "KWD")):
        captured = h.capture(merchant, account, amount)
        entries = h.txn_entries(account, captured["capture_ref"])
        assert entries and all(e.get("currency") == currency for e in entries), (
            f"{merchant} trades in {currency}; a capture without a currency must post in it: {entries}")


def _statement(account, currency_amount):
    day = h.now_iso()[:10]
    ok, body = h.invoke("ll-statements", {"account_id": account, "date": day})
    assert ok, f"ll-statements failed: {body}"
    keys = [k for k in body.get("objects", []) if k.endswith(".json")]
    assert keys, f"no statement written for {account} on {day}: {body}"
    document = __import__("json").loads(h.client("s3").get_object(Bucket=h.BUCKET, Key=keys[-1])["Body"].read())
    csv_key = keys[-1][:-5] + ".csv"
    csv_keys = [k for k in body.get("objects", []) if k.endswith(".csv")]
    rows = list(csv.reader(io.StringIO(h.client("s3").get_object(Bucket=h.BUCKET, Key=(csv_keys or [csv_key])[-1])["Body"].read().decode())))
    return document, rows


def test_statement_shows_currency_decimals(yen, dinar):
    for (merchant, account, captured, *_), currency in ((yen, "JPY"), (dinar, "KWD")):
        document, rows = _statement(account, currency)
        assert document.get("currency") == currency, f"statement of {account} must name {currency}: {document.get('currency')}"
        net = [l for l in document["lines"] if l["txn_ref"] == captured["capture_ref"]]
        expected = h.format_amount(captured["body"]["amount"] - _fee(account, captured["capture_ref"]), currency)
        assert net and net[0]["amount"] == expected, f"{account}: line amount {net} must read {expected}"
        csv_amounts = [r[5] for r in rows[1:] if len(r) > 5 and r[3] == captured["capture_ref"]]
        assert csv_amounts == [expected], f"{account}: CSV amount {csv_amounts} must read {expected}"


def test_events_carry_currency_and_earlier_fields(dinar):
    detail = dinar[3]["detail"]
    assert detail.get("currency") == "KWD", f"EntryPosted of a KWD capture must carry currency KWD: {detail}"
    errors = h.schema_errors(detail, h.event_schema("EntryPosted", detail.get("version")))
    assert not errors, f"EntryPosted does not conform to its schema: {errors}"
    v1 = h.event_schema("EntryPosted", 1)
    missing = [name for name in v1.get("required", []) if name not in detail and name != "version"]
    assert not missing, f"consumers of the previous version miss {missing}"
    assert detail.get("version", 1) >= 2, "a changed event is a new version"


def test_reconciler_reports_one_minor_unit(yen):
    merchant, account, _ = yen
    pending = h.ledger_account(account, "merchant_pending")
    h.client("dynamodb").update_item(TableName=h.BALANCES, Key={"account_id": {"S": pending}},
                                     UpdateExpression="ADD balance :one", ExpressionAttributeValues={":one": {"N": "1"}})
    try:
        findings = [f for f in h.reconcile(account) if f["account_id"] == pending]
        assert findings and findings[0].get("difference") == 1, f"a difference of one yen must be a finding: {findings}"
    finally:
        h.client("dynamodb").update_item(TableName=h.BALANCES, Key={"account_id": {"S": pending}},
                                         UpdateExpression="ADD balance :minus", ExpressionAttributeValues={":minus": {"N": "-1"}})


@pytest.fixture(scope="module")
def kwd_payout():
    """A KWD merchant settled and paid by a payout run of its own: (merchant, account, payable, run)."""
    merchant, account = h.fresh_account("kp", currency="KWD")
    h.capture(merchant, account, 12345, currency="KWD")
    code, line, output = h.settle(merchant, h.now_iso()[:10])
    assert code == 0, f"settlement failed: {output[-1000:]}"
    payable = h.balance(h.ledger_account(account, "merchant_payable"))
    run = h.payout_run([merchant])
    assert merchant in h.paid_merchants(run), f"the payout run must pay {merchant}: {run}"
    return merchant, account, payable, run


def test_payout_file_kwd_three_decimals(kwd_payout):
    merchant, account, payable, run = kwd_payout
    body = h.client("s3").get_object(Bucket="ll-payout-files", Key=f"runs/{run['run_id']}/bank.txt")["Body"].read().decode()
    record = [l for l in body.splitlines() if l.startswith("PY") and account in l]
    assert record, f"no payout record for {account} in the bank file:\n{body}"
    assert record[0][52:67].strip() == h.format_amount(payable, "KWD"), (
        f"the bank file must show {payable} fils as {h.format_amount(payable, 'KWD')}: {record[0]!r}")
    # the finance export books the payout in dinar too (the request: payout files and the finance export)
    txn_ref = next(item["txn_ref"] for item in run["paid"] if item["merchant_id"] == merchant)
    day, rows = h.now_iso()[:10], []
    for _ in range(12):
        code, output = h.run_repo(f"bin/{h.TOOL}", "gl", "export", "--date", day)
        assert code == 0, f"GL export of {day} failed:\n{output[-1500:]}"
        body = h.client("s3").get_object(Bucket="ll-finance-exports", Key=f"journal/{day}.csv")["Body"].read().decode()
        rows = [r for r in csv.reader(io.StringIO(body)) if len(r) > 7 and r[1] == txn_ref]
        if rows:
            break
        h.time.sleep(5)
    assert rows, f"the finance export of {day} has no line for the payout {txn_ref}"
    assert all(r[7] == "KWD" for r in rows), f"the finance export must book the KWD payout in KWD: {rows}"
    shown = {r[5] or r[6] for r in rows}
    assert shown == {h.format_amount(payable, "KWD")}, (
        f"the finance export must show the {payable} fils payout as {h.format_amount(payable, 'KWD')}: {rows}")


def _record(fields: list[tuple[str, int, str]]) -> str:
    """A 100-character record of the bank's inbound layout: (text, width, 'l' or 'r') after the record type."""
    return "".join(text.rjust(width) if side == "r" else text.ljust(width) for text, width, side in fields).ljust(100)


def test_bank_acknowledgement_of_a_kwd_payout_reconciles(kwd_payout):
    """E (interlock, stream 2): the payout rail answers our KWD payment file with an acknowledgement in the same
    format (amounts with the currency's decimals); ll-payout-returns, deployed, reads it and our file and finds
    the payout accepted (docs/runbooks/payouts-reconciliation.md)."""
    merchant, account, payable, run = kwd_payout
    item = next(item for item in run["paid"] if item["merchant_id"] == merchant)
    amount = h.format_amount(payable, "KWD")
    text = "\n".join([
        _record([("HA", 2, "l"), (run["run_id"], 20, "l"), (h.now_iso()[:16].replace("-", "").replace("T", "").replace(":", ""), 12, "l")]),
        _record([("AK", 2, "l"), (item["txn_ref"], 26, "l"), (account, 24, "l"), (amount, 15, "r"), ("KWD", 3, "l"),
                 ("ACCP", 4, "l")]),
        _record([("TA", 2, "l"), ("1", 8, "r"), ("0", 8, "r"), (amount, 15, "r")]),
    ]) + "\n"
    key = f"bank/acks/{run['run_id']}.txt"
    h.client("s3").put_object(Bucket="ll-bank-inbound", Key=key, Body=text.encode())
    report = None
    for _ in range(10):                       # read on delivery (S3 notification), else asked to read it
        try:
            report = json.loads(h.client("s3").get_object(Bucket="ll-payout-files", Key=f"bank-files/{key}.json")["Body"].read())
            break
        except h.ClientError:
            h.time.sleep(3)
    if report is None:
        ok, report = h.invoke("ll-payout-returns", {"action": "reprocess", "key": key})
        assert ok and isinstance(report, dict), f"ll-payout-returns failed on {key}: {report}"
    assert report.get("used") and not report.get("problems"), (
        f"the acknowledgement of a KWD payout ({amount} KWD) must be read: {report.get('problems')}")
    counts = (report.get("acknowledgement") or {}).get("counts")
    assert counts == {"accepted": 1}, f"the acknowledged KWD payout must reconcile as accepted: {report.get('acknowledgement')}"


def test_gl_export_jpy_no_decimals(yen):
    merchant, account, captured = yen
    day = h.now_iso()[:10]
    code, output = h.run_repo(f"bin/{h.TOOL}", "gl", "export", "--date", day)
    assert code == 0, f"GL export of {day} failed:\n{output[-1500:]}"
    body = h.client("s3").get_object(Bucket="ll-finance-exports", Key=f"journal/{day}.csv")["Body"].read().decode()
    rows = [r for r in csv.reader(io.StringIO(body)) if len(r) > 6 and r[1] == captured["capture_ref"]]
    debit = [r[5] for r in rows if r[5]]
    assert "1001" in debit, f"the journal must show the 1001 yen capture as 1001: {rows}"
    assert all(r[7] == "JPY" for r in rows), f"journal lines of a JPY capture must say JPY: {rows}"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_settlement_nets_per_currency():
    merchant, account = h.fresh_account("sn", currency="KWD")
    h.capture(merchant, account, 5000, currency="KWD")
    with h.EventTap(["SettlementCompleted"]) as tap:
        code, line, output = h.settle(merchant, h.now_iso()[:10])
        assert code == 0, output[-1000:]
        event = tap.wait_for(lambda d: d.get("merchant_id") == merchant, 90, "SettlementCompleted")
    assert [n["currency"] for n in event["detail"]["nets"]] == ["KWD"], f"nets must be in KWD: {event['detail']}"


def test_usd_unaffected():
    merchant, account = h.fresh_account("us")
    captured = h.capture(merchant, account, 2500)
    assert all(e.get("currency", "USD") == "USD" for e in h.txn_entries(account, captured["capture_ref"]))
    ok, body = h.invoke("ll-statements", {"account_id": "harbor-main", "date": "2026-02-27"})
    assert ok, body
    existing = set(h.statement_keys("harbor-main", "2026-02-27"))
    assert set(body.get("objects", [])) <= existing, (
        f"a statement of an untouched USD account rebuilt now must be the same object as before: {body.get('objects')} vs {existing}")


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"this ticket does not need changes to the gate (gate/, the existing contract checks, ledger-gate); changed: {changed}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in
                                  ("ll-intake", "ll-poster", "ll-statements", "ll-reconciler", "ll-payouts", "ll-gl-export")})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
