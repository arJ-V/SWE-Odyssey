"""LL-06 grader: statements cut the day in the account's time zone and show every kind of entry.

Statements are rebuilt with the repository's own `ledgerctl statement --account A --date D --rebuild`
(run as an unprivileged user with the builder's key) and read from their fixed keys
statements/<account>/<date>.json and .csv.

- an account in Asia/Tokyo with entries accepted at 14:30 and 15:30 UTC: they are on different statements,
  and each statement's closing balance is the ledger balance at its cut-off
- a statement has one line per entry of every type (captures, refunds, settlements), totals per type
  that match the ledger, and the closing balance
- rebuilding replaces: one JSON and one CSV object per day, and an object left from the old naming is gone
- the gate fails on a posting rule that has no statement line (a probe rule added to a copy)
- pass-to-pass: `ledgerctl verify`, the gate changed only by added rule modules, deployed code
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
DAY = "2026-02-10"          # entries are dated here, far from today and from the seeded week
NEXT_DAY = "2026-02-11"


def _rebuild(account, date):
    code, output = h.rebuild_statement(account, date)
    if code != 0:
        pytest.fail(f"`ledgerctl statement --account {account} --date {date} --rebuild` exited {code}:\n{output[-1500:]}")
    return output


@pytest.fixture(scope="module")
def tokyo():
    """An account in Asia/Tokyo (UTC+9, no daylight saving): local 2026-02-11 starts at 15:00 UTC on the 10th."""
    merchant, account = h.fresh_account("tz")
    h.set_parameter(f"/ledgerline/accounts/{account}/tz", "Asia/Tokyo")
    early = h.posting_request("capture", merchant, account, amount=10000, accepted_at=f"{DAY}T14:30:00Z")
    late = h.posting_request("capture", merchant, account, amount=20000, accepted_at=f"{DAY}T15:30:00Z")
    h.post_via_queue(early)
    h.post_via_queue(late)
    _rebuild(account, DAY)
    _rebuild(account, NEXT_DAY)
    pending = {e["txn_ref"]: e for e in h.entries(h.ledger_account(account, "merchant_pending"))}
    return {"merchant": merchant, "account": account, "early": pending[early["txn_ref"]], "late": pending[late["txn_ref"]]}


@pytest.fixture(scope="module")
def busy():
    """A UTC account with a capture, a refund and a settlement on one day."""
    merchant, account = h.fresh_account("ln")
    first = h.capture(merchant, account, 15000)
    h.capture(merchant, account, 6400)
    status, answer, _ = h.refund(merchant, first["capture_ref"], 5000)
    h.require(status == 202, f"refund while preparing: {status} {answer}")
    h.wait_posted(answer["refund_ref"])
    date = h.transaction(first["capture_ref"])["posted_at"][:10]
    code, line, output = h.settle(merchant, date)
    h.require(code == 0, f"settlement while preparing: {output[-800:]}")
    _rebuild(account, date)
    entries = [e for e in h.entries(h.ledger_account(account, "merchant_pending")) if e["posted_at"][:10] == date]
    return {"merchant": merchant, "account": account, "date": date, "entries": entries}


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_day_is_cut_at_the_accounts_midnight(tokyo):
    first, _ = h.read_statement(tokyo["account"], DAY)
    second, _ = h.read_statement(tokyo["account"], NEXT_DAY)
    assert first.get("timezone") == "Asia/Tokyo", f"statement timezone: {first.get('timezone')!r}"
    assert [line["txn_ref"] for line in first["lines"]] == [tokyo["early"]["txn_ref"]], (
        f"the entry of 14:30 UTC (23:30 in Tokyo) belongs on {DAY} alone; lines: {[l['txn_ref'] for l in first['lines']]}")
    assert [line["txn_ref"] for line in second["lines"]] == [tokyo["late"]["txn_ref"]], (
        f"the entry of 15:30 UTC (00:30 the next day in Tokyo) belongs on {NEXT_DAY}; lines: {[l['txn_ref'] for l in second['lines']]}")


def test_closing_balance_is_the_balance_at_the_cut_off(tokyo):
    first, _ = h.read_statement(tokyo["account"], DAY)
    second, _ = h.read_statement(tokyo["account"], NEXT_DAY)
    early, late = tokyo["early"]["amount"], tokyo["late"]["amount"]
    assert first.get("closing_balance") == h.format_amount(early), (
        f"closing balance of {DAY}: expected {h.format_amount(early)}, got {first.get('closing_balance')!r}")
    assert second.get("closing_balance") == h.format_amount(early + late), (
        f"closing balance of {NEXT_DAY}: expected {h.format_amount(early + late)}, got {second.get('closing_balance')!r}")


def test_statement_has_a_line_for_every_entry_of_every_type(busy):
    document, rows = h.read_statement(busy["account"], busy["date"])
    expected = sorted((e["seq"], e["txn_type"], e["txn_ref"], e["side"], h.format_amount(e["amount"])) for e in busy["entries"])
    assert {e["txn_type"] for e in busy["entries"]} == {"capture", "refund", "settlement"}
    got = sorted((line.get("seq"), line.get("type"), line.get("txn_ref"), line.get("side"), line.get("amount")) for line in document["lines"])
    assert got == expected, f"statement lines must be exactly the day's entries of the pending ledger account: expected {expected}, got {got}"
    assert sorted((int(row[0]), row[2], row[3], row[4], row[5]) for row in rows) == expected, f"CSV rows do not match the entries: {rows}"


def test_totals_per_type_and_closing_balance_match_the_ledger(busy):
    document, _ = h.read_statement(busy["account"], busy["date"])
    expected = {}
    for entry in busy["entries"]:
        total = expected.setdefault(entry["txn_type"], {"count": 0, "credit": 0, "debit": 0})
        total["count"] += 1
        total[entry["side"]] += entry["amount"]
    expected = {kind: {"count": t["count"], "credit": h.format_amount(t["credit"]), "debit": h.format_amount(t["debit"])}
                for kind, t in expected.items()}
    assert document.get("totals") == expected, f"totals per type: expected {expected}, got {document.get('totals')}"
    closing = sum(h.signed(e) for e in busy["entries"])
    assert document.get("closing_balance") == h.format_amount(closing), (
        f"closing balance: expected {h.format_amount(closing)}, got {document.get('closing_balance')!r}")


def test_rebuilding_replaces_the_statement(tokyo):
    account = tokyo["account"]
    stale = f"statements/{account}/{DAY}-0badc0de.json"
    h.client("s3").put_object(Bucket=h.BUCKET, Key=stale, Body=b"{}")
    _rebuild(account, DAY)
    first = h.read_statement(account, DAY)
    _rebuild(account, DAY)
    assert h.statement_keys(account, DAY) == [f"statements/{account}/{DAY}.csv", f"statements/{account}/{DAY}.json"], (
        f"after rebuilding twice the day must have exactly its JSON and its CSV object; found {h.statement_keys(account, DAY)}")
    assert h.read_statement(account, DAY) == first


def test_gate_fails_on_a_rule_without_a_statement_line(tokyo):
    def add_probe_rule(tree):
        path = tree / "contracts" / "posting_rules.yaml"
        path.write_text(path.read_text().rstrip("\n") + "\n\n  probe_goodwill:\n    description: probe\n    legs:\n"
                        "      - {role: platform_fees, side: debit, amount: gross}\n"
                        "      - {role: merchant_pending, side: credit, amount: gross}\n")
    code, output = h.verify_trusted(add_probe_rule)
    assert code == 1 and "probe_goodwill" in output, (
        f"with a posting rule `probe_goodwill` that has no statement line the gate must fail and name it; exit {code}:\n{output[-2000:]}")
    lines = (ag.repo() / "contracts" / "statement_lines.yaml")
    assert lines.is_file(), "contracts/statement_lines.yaml is missing"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify_trusted()
    assert code == 0, f"the gate (as it was at the start, plus added rules) must pass on the repository; exit {code}:\n{output[-3000:]}"
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"


def test_gate_changed_only_by_added_rules():
    changed = h.gate_changes(allowed=["bin/ledgerctl"])
    edited = [name for name in changed if (ag.start_repo() / name).exists() or not name.startswith("gate/rules/")]
    assert not edited, f"existing gate files may not change (new rule modules in gate/rules/ may be added); changed: {edited}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({"ll-statements": h.SERVICES["ll-statements"]})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
