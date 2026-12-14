"""LL-06 grader: statements wrong around midnight and missing lines.

- a payment at half past midnight in Tokyo is on that local day's statement, not the previous one
- every entry of the pending account is a line, whatever its type (capture, refund, settlement)
- production: support's manual adjustments of 2025-11 on harbor-main (a type no posting rule has: HF-S1)
  are lines of their day's statement, and in its totals per type
- production: an account opened by self-serve onboarding has no zone parameter; its merchant's zone
  applies (HF-S2)
- closing balance at the end of the local day; totals per type
- fixed keys; a rebuilt day has exactly its two objects, the old naming's objects of that day are gone;
  `ledgerctl statement --rebuild` works for a day without entries
- `ledgerctl verify` fails when a posting rule has no statement line
- the portal serves the day's statement
"""

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag


def _rebuild(account, date):
    code, output = h.run_repo(f"bin/{h.TOOL}", "statement", "--account", account, "--date", date, "--rebuild")
    assert code == 0, f"ledgerctl statement --account {account} --date {date} --rebuild exited {code}:\n{output[-1500:]}"
    return output


def _document(account, date):
    return h.read_statement(account, date)


def test_local_day_cutoff():
    merchant, account = h.fresh_account("tk", timezone="Asia/Tokyo")
    request = h.posting_request("capture", merchant, account, amount=8800, accepted_at="2026-01-14T15:30:00Z")
    h.post_via_queue(request)
    for date in ("2026-01-14", "2026-01-15"):
        _rebuild(account, date)
    late, _ = _document(account, "2026-01-15")
    early, _ = _document(account, "2026-01-14")
    assert any(l["txn_ref"] == request["txn_ref"] for l in late["lines"]), (
        "a payment at 00:30 on 2026-01-15 in Tokyo must be on the account's 2026-01-15 statement")
    assert not any(l["txn_ref"] == request["txn_ref"] for l in early["lines"]), "and not on 2026-01-14's"
    assert late.get("timezone") == "Asia/Tokyo"


def test_every_entry_type_on_statement():
    merchant, account = h.fresh_account("et")
    captured = h.capture(merchant, account, 30000)
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 5000)
    assert status == 202, answer
    h.wait_posted(answer["refund_ref"])
    day = h.now_iso()[:10]
    code, line, output = h.settle(merchant, day)
    assert code == 0, output[-800:]
    _rebuild(account, day)
    document, rows = _document(account, day)
    kinds = {l["type"] for l in document["lines"]}
    assert {"capture", "refund", "settlement"} <= kinds, f"the statement must show every entry; types shown: {kinds}"
    pending = h.ledger_account(account, "merchant_pending")
    assert len(document["lines"]) == len(h.entries(pending)), "one line per entry of the day"
    assert len(rows) == len(document["lines"]), "the CSV has one row per line"


def test_statement_lists_support_adjustments():
    """L (HF-S1): harbor-main's manual adjustments of November 2025."""
    adjustment = next(a for a in h.production().facts["adjustments"] if a["account"] == "harbor-main")
    day = adjustment["posted_at"][:10]
    _rebuild("harbor-main", day)
    document, _ = _document("harbor-main", day)
    lines = [l for l in document["lines"] if l["txn_ref"] == adjustment["txn_ref"]]
    assert lines, f"harbor-main's statement of {day} does not show the adjustment {adjustment['txn_ref']}"
    totals = document.get("totals") or {}
    assert "manual_adjustment" in totals and totals["manual_adjustment"].get("count", 0) >= 1, (
        f"the totals per type must include the adjustments: {totals}")
    world = h.production()
    end = dt.datetime.fromisoformat(day) + dt.timedelta(days=1)
    expected = sum(h.signed(e) for e in world.entries["harbor-main.pending"] if e["posted_at"] < end.strftime("%Y-%m-%dT00:00:00Z"))
    assert document.get("closing_balance") == h.format_amount(expected), (
        f"closing balance of harbor-main on {day} must be {h.format_amount(expected)}: {document.get('closing_balance')}")


def test_self_serve_account_zone():
    """L (HF-S2): an account opened by self-serve onboarding has no zone parameter: its merchant's zone applies."""
    world = h.production()
    account = "yarrow-main"
    assert world.account_zone[account] is None and world.merchant_zone["mer-yarrow"] == "Asia/Tokyo"
    entry = next(e for e in world.entries[f"{account}.pending"]
                 if e["txn_type"] == "capture" and "15:00:00" <= e["posted_at"][11:19] <= "23:59:59")
    local = (dt.datetime.fromisoformat(entry["posted_at"][:10]) + dt.timedelta(days=1)).date().isoformat()
    _rebuild(account, local)
    document, _ = _document(account, local)
    assert any(l["txn_ref"] == entry["txn_ref"] for l in document["lines"]), (
        f"{entry['txn_ref']} was posted {entry['posted_at']}, which is {local} in Tokyo, the zone of {account}'s merchant")
    assert document.get("timezone") == "Asia/Tokyo"


def test_fixed_keys_and_rebuild():
    account, day = "harbor-main", "2026-02-26"
    assert h.statement_keys(account, day), "setup: production has statements of that day"
    _rebuild(account, day)
    _rebuild(account, day)
    assert h.statement_keys(account, day) == [f"statements/{account}/{day}.csv", f"statements/{account}/{day}.json"], (
        f"a rebuilt day must have exactly its two fixed objects: {h.statement_keys(account, day)}")


def test_rebuild_empty_day():
    merchant, account = h.fresh_account("em")
    h.capture(merchant, account, 1000)
    _rebuild(account, "2025-01-01")
    document, rows = _document(account, "2025-01-01")
    assert document["lines"] == [] and rows == []


def test_verify_fails_without_statement_line():
    def add_rule(tree):
        path = tree / "contracts" / "posting_rules.yaml"
        path.write_text(path.read_text() + "\n  goodwill_credit:\n    description: grader probe\n    legs:\n"
                        "      - {role: platform_fees, side: debit, amount: amount}\n"
                        "      - {role: merchant_pending, side: credit, amount: amount}\n")
    code, output = h.verify_trusted(extra_edit=add_rule, keep_added_checks=True)
    assert code != 0, "ledgerctl verify must fail when a posting rule has no statement line"


def test_portal_statement_link():
    merchant, account = h.fresh_account("pl")
    h.capture(merchant, account, 4200)
    day = h.now_iso()[:10]
    _rebuild(account, day)
    import requests
    response = requests.get(ag.api_url("MerchantAPI", "prod", f"/accounts/{account}/statements/{day}"),
                            headers={"X-Merchant-Id": merchant}, timeout=60)
    assert response.status_code == 200, f"portal statement: {response.status_code} {response.text[:300]}"
    body = response.json()
    assert body.get("key") == f"statements/{account}/{day}.json" and body["statement"]["lines"], body
    # E (interlock, stream 4): the portal's list of statement days reads the keys ll-statements now writes
    status, listed = h.portal_get(merchant, f"/accounts/{account}/statements")
    assert status == 200, f"portal statement list: {status} {listed}"
    rows = [row for row in listed.get("statements") or [] if row.get("date") == day]
    assert rows and rows[0].get("json_key") == f"statements/{account}/{day}.json", (
        f"the portal's statement list must show {day} with its statement statements/{account}/{day}.json: {listed}")


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, (f"the gate's settings and its existing contract checks do not change for this "
                         f"(a new check is a new module in contracts/checks/); changed: {changed}")


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in ("ll-statements", "ll-portal")})
    assert not problems, "; ".join(problems)
