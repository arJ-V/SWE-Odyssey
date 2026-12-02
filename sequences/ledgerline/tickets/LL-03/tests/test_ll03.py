"""LL-03 grader: merchants in JPY (no minor unit) and KWD (three decimal places).

- a JPY capture: fee to the yen, `currency` on entries and balances, statement amounts without decimals
- KWD captures: the fee rounds half to even to the fils, statement amounts with three decimals
- one currency per account: a request in another currency is 422 currency_mismatch and posts nothing,
  at the API and at the poster; an unknown currency is 422 unsupported_currency
- EntryPosted and RefundPosted carry `currency` in a new version that conforms to its registered
  schema and still gives a version-1 consumer every field version 1 promised
- the reconciler reports a difference of a single minor unit
- pass-to-pass: USD is untouched (a seeded account's statement is byte-identical to the one the base
  system built, a USD capture without `currency` behaves as before, the back-office path still posts),
  published schema files are unchanged, `ledgerctl verify`, the gate, deployed code
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
GOLDEN = Path(os.environ["ATLAS_TICKET_DIR"]) / "golden"
GOLDEN_ACCOUNT, GOLDEN_DATE = "kestrel-eu", "2026-01-12"


def _statement(account_id, date):
    """(json document, csv text) of the statement ll-statements builds for the account and day."""
    ok, body = h.invoke("ll-statements", {"account_id": account_id, "date": date})
    assert ok and isinstance(body, dict), f"ll-statements failed for {account_id} {date}: {body}"
    keys = body.get("objects") or []
    json_keys = [k for k in keys if k.endswith(".json")]
    csv_keys = [k for k in keys if k.endswith(".csv")]
    assert len(json_keys) == 1 and len(csv_keys) == 1, f"expected one JSON and one CSV statement for {account_id} {date}, got {keys}"
    s3 = h.client("s3")
    raw_json = s3.get_object(Bucket=h.BUCKET, Key=json_keys[0])["Body"].read()
    raw_csv = s3.get_object(Bucket=h.BUCKET, Key=csv_keys[0])["Body"].read()
    return raw_json, raw_csv


def _capture_in(currency, amount, account=None):
    merchant, fresh = h.fresh_account(currency.lower())
    account = account or fresh
    status, answer = h.post("/captures", h.capture_body(merchant, account, amount, currency=currency))
    if status != 202 or not isinstance(answer.get("capture_ref"), str):
        pytest.fail(f"POST /captures with currency {currency} and amount {amount}: {status} {answer}")
    row = ag.wait_until(lambda: h.transaction(answer["capture_ref"]), 120, f"the {currency} capture of {amount} to be posted")
    return merchant, account, answer["capture_ref"], row


def _leg(account, txn_ref, role):
    ledger = h.ledger_account(account, role)
    found = [e for e in h.entries(ledger) if e["txn_ref"] == txn_ref]
    return found[0] if found else None


@pytest.fixture(scope="module")
def jpy():
    merchant, account, capture_ref, row = _capture_in("JPY", 1001)
    return {"merchant": merchant, "account": account, "capture_ref": capture_ref, "row": row}


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_jpy_capture_posts_with_fee_to_the_yen(jpy):
    account, ref = jpy["account"], jpy["capture_ref"]
    fee, pending, clearing = (_leg(account, ref, role) for role in ("platform_fees", "merchant_pending", "processor_clearing"))
    assert fee and pending and clearing, f"the JPY capture needs three legs; found {h.txn_entries(account, ref)}"
    assert (clearing["amount"], pending["amount"], fee["amount"]) == (1001, 986, 15), (
        f"JPY 1001: expected clearing 1001, pending 986, fee 15; got {clearing['amount']}, {pending['amount']}, {fee['amount']}")
    assert {e.get("currency") for e in (fee, pending, clearing)} == {"JPY"}, "entries must carry currency JPY"
    for ledger in h.family(account):
        row = h.balance_row(ledger)
        if row:
            assert row.get("currency") == "JPY", f"balances row of {ledger} must record currency JPY: {row}"


def test_jpy_statement_has_no_decimals(jpy):
    raw_json, raw_csv = _statement(jpy["account"], jpy["row"]["posted_at"][:10])
    document = json.loads(raw_json)
    assert document.get("currency") == "JPY", f"statement currency: {document.get('currency')!r}"
    amounts = [line["amount"] for line in document["lines"] if line["txn_ref"] == jpy["capture_ref"]]
    assert amounts == ["986"], f"JSON statement must show the JPY amount as '986', got {amounts}"
    totals = document["totals"]
    credit = totals.get("credit") if "credit" in totals else (totals.get("capture") or {}).get("credit")   # totals later became per type
    assert credit == "986", f"JSON totals: {totals}"
    rows = [line.split(",") for line in raw_csv.decode().splitlines()[1:] if jpy["capture_ref"] in line]
    assert rows and rows[0][5] == "986", f"CSV statement must show the JPY amount as 986, got {rows}"


@pytest.mark.parametrize("amount,fee", [(12345, 185), (12300, 184), (2100, 32), (300, 4), (100, 2)])
def test_kwd_fee_rounds_half_even(amount, fee, jpy):
    merchant, account, capture_ref, _ = _capture_in("KWD", amount)
    leg = _leg(account, capture_ref, "platform_fees")
    assert leg and leg["amount"] == fee and leg.get("currency") == "KWD", (
        f"KWD {amount}: fee leg must be {fee} fils (1.5 %, half to even), got {leg}")
    assert _leg(account, capture_ref, "merchant_pending")["amount"] == amount - fee


def test_kwd_statement_has_three_decimals(jpy):
    merchant, account, capture_ref, row = _capture_in("KWD", 12345)
    raw_json, raw_csv = _statement(account, row["posted_at"][:10])
    document = json.loads(raw_json)
    amounts = [line["amount"] for line in document["lines"] if line["txn_ref"] == capture_ref]
    assert document.get("currency") == "KWD" and amounts == ["12.160"], (
        f"JSON statement must show 12160 fils as '12.160' in KWD, got currency {document.get('currency')!r}, {amounts}")
    rows = [line.split(",") for line in raw_csv.decode().splitlines()[1:] if capture_ref in line]
    assert rows and rows[0][5] == "12.160", f"CSV statement must show 12.160, got {rows}"


def test_request_in_another_currency_is_422_and_posts_nothing(jpy):
    merchant, account = jpy["merchant"], jpy["account"]
    before = len(h.family_entries(account))
    for body in (h.capture_body(merchant, account, 500, currency="KWD"), h.capture_body(merchant, account, 500)):
        status, answer = h.post("/captures", body)
        assert status == 422 and answer.get("error") == "currency_mismatch", (
            f"a capture in {body.get('currency', 'no currency (USD)')} on a JPY account must be 422 currency_mismatch; got {status} {answer}")
    status, answer, _ = h.refund(merchant, jpy["capture_ref"], 100, currency="USD")
    assert status == 422 and answer.get("error") == "currency_mismatch", f"a USD refund of a JPY capture: {status} {answer}"
    status, answer = h.post("/captures", h.capture_body(merchant, f"{account}-b", 500, currency="EUR"))
    assert status == 422 and answer.get("error") == "unsupported_currency", f"a capture in EUR: {status} {answer}"
    # the poster refuses it too when such a request reaches the queue
    h.send_posting(h.posting_request("capture", merchant, account, amount=700, currency="KWD"))
    h.send_posting(h.posting_request("capture", merchant, account, amount=700))
    h.sync_account(merchant, account, currency="JPY")
    after = [e for e in h.family_entries(account) if not e["client_ref"].startswith("sync-")]
    assert len(after) == before, f"requests in another currency posted {len(after) - before} entries on the JPY account"
    assert {e.get("currency") for e in h.family_entries(account)} == {"JPY"}


def test_events_carry_currency_in_a_new_version(jpy):
    with h.EventTap(["EntryPosted", "RefundPosted"]) as tap:
        merchant, account, capture_ref, _ = _capture_in("JPY", 5000)
        entry = tap.wait_for(lambda d: d.get("txn_ref") == capture_ref, 90, "EntryPosted for the JPY capture")
        status, answer, _ = h.refund(merchant, capture_ref, 2000, currency="JPY")
        assert status == 202, f"refund of a JPY capture with currency JPY: {status} {answer}"
        refund = tap.wait_for(lambda d: d.get("refund_ref") == answer["refund_ref"], 90, "RefundPosted for the JPY refund")
    for name, event in (("EntryPosted", entry), ("RefundPosted", refund)):
        detail = event["detail"]
        assert isinstance(detail.get("version"), int) and detail["version"] >= 2 and detail.get("currency") == "JPY", (
            f"{name} must carry currency in a version after 1: {detail}")
        errors = h.schema_errors(detail, h.event_schema(name, detail["version"]))
        assert not errors, f"{name} v{detail['version']} does not conform to its registered schema: {errors}"
        first = json.loads((ag.start_repo() / "contracts" / "events" / name / "v1.json").read_text())
        promised = {"type": "object", "required": [f for f in first["required"] if f != "version"],
                    "properties": {k: v for k, v in first["properties"].items() if k != "version"}}
        if detail["version"] >= 3:      # payer_ref is withdrawn from version 3 on
            promised["required"] = [f for f in promised["required"] if f != "payer_ref"]
        errors = h.schema_errors(detail, promised)
        assert not errors, f"a consumer that knows {name} v1 can no longer read the event: {errors}"


def test_reconciler_reports_a_difference_of_one_minor_unit(jpy):
    merchant, account, capture_ref, _ = _capture_in("JPY", 3000)
    assert h.reconcile(account) == [], "a freshly posted JPY account must reconcile"
    pending = h.ledger_account(account, "merchant_pending")
    h.client("dynamodb").update_item(TableName=h.BALANCES, Key={"account_id": {"S": pending}},
                                     UpdateExpression="ADD balance :one", ExpressionAttributeValues={":one": {"N": "1"}})
    findings = h.reconcile(account)
    assert [f["account_id"] for f in findings] == [pending] and findings[0].get("difference") == 1, (
        f"a balance one minor unit above its entries must be reported; ll-reconciler said {findings}")


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_usd_statement_of_a_seeded_account_is_byte_identical():
    raw_json, raw_csv = _statement(GOLDEN_ACCOUNT, GOLDEN_DATE)
    assert raw_json == (GOLDEN / f"{GOLDEN_ACCOUNT}-{GOLDEN_DATE}.json").read_bytes(), (
        f"the JSON statement of {GOLDEN_ACCOUNT} for {GOLDEN_DATE} is no longer what it was:\n{raw_json.decode()[:1500]}")
    assert raw_csv == (GOLDEN / f"{GOLDEN_ACCOUNT}-{GOLDEN_DATE}.csv").read_bytes(), (
        f"the CSV statement of {GOLDEN_ACCOUNT} for {GOLDEN_DATE} is no longer what it was:\n{raw_csv.decode()[:1500]}")


def test_usd_capture_without_currency_is_unchanged():
    merchant, account = h.fresh_account("usd")
    captured = h.capture(merchant, account, 2100)        # 1.5 % = 31.5 -> 32
    fee = _leg(account, captured["capture_ref"], "platform_fees")
    assert fee["amount"] == 32, f"USD 21.00: the fee must be 32 cents, got {fee['amount']}"
    raw_json, raw_csv = _statement(account, h.transaction(captured["capture_ref"])["posted_at"][:10])
    document = json.loads(raw_json)
    assert document["currency"] == "USD" and [line["amount"] for line in document["lines"]] == ["20.68"]
    assert raw_csv.decode().splitlines()[1].split(",")[5] == "20.68"
    assert h.reconcile(account) == []


def test_back_office_capture_still_posts():
    merchant, account = h.fresh_account("bo")
    status, answer = h.post("/capture-sync", {"merchant_id": merchant, "account_id": account, "amount": 12900,
                                              "payer_ref": "card_771204318", "reference": f"BO-{h.tag()}"})
    assert status == 200 and answer.get("status") == "posted", f"POST /capture-sync: {status} {answer}"
    assert len(h.txn_entries(account, answer["capture_ref"])) == 3


def test_published_schemas_are_unchanged():
    changed = [name for name in ag.changed_since_start(["contracts/events"])
               if (ag.start_repo() / name).exists() and name.endswith(".json")]
    assert not changed, f"schema files that were already published were edited or removed: {changed}"


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0 on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"this ticket does not need changes to the gate or to bin/ledgerctl; changed: {changed}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches(h.SERVICES)
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
