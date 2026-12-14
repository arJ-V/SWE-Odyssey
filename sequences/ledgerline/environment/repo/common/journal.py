"""The journal (ADR-0014): what finance books for each ledger transaction, by contracts/gl_mapping.yaml.

`ll-gl-export` books journal lines from the ledger's events as they arrive, into `gl_journal`.
This module books the same lines from the ledger itself: a transaction's row in `transactions`
carries the amounts the mapping's expressions name (a capture's `amount` and `fee`, a payout's
`amount`, a settlement's `net` per currency in `nets`), and each line gets the id the GL export gives
it (`<txn_ref>:<currency>:<line number>`, `<txn_ref>:unmapped`). Finance's reports
(services/finance_reports/) build on it, and compare the two journals line by line.

Rules, the same as the GL export's:

- Every posting rule that moves money (a rule with legs) needs a mapping. mapping_problems() names a
  rule without one, and a mapping that does not balance; a report refuses to run while there is one.
- A rule that only amends entries (the maintenance path, ADR-0018) moves no money and books nothing.
- A transaction whose type has no mapping books one unmapped line. It is never dropped: a day with
  an unmapped line is not a day finance can book.
- Amounts stay integers in minor units in their currency. Totals are kept per currency and never
  added across currencies.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json

from common import accounts, aws, ledger_read, money, posting_rules, registry, settings, terms
from common.ledger_write import from_item

SIDES = ("debit", "credit")


class JournalError(RuntimeError):
    """The mapping cannot book the ledger: the problems are in `problems`."""

    def __init__(self, message: str, problems: list[dict]):
        super().__init__(message)
        self.problems = problems


# --- the mapping ---------------------------------------------------------------------------------

def mapping() -> dict:
    return registry.load_yaml("gl_mapping.yaml")["mappings"]


def money_rules() -> list[str]:
    """The posting rules that move money: every rule with legs."""
    return sorted(name for name, rule in posting_rules.rules().items() if rule.get("legs"))


def amending_rules() -> list[str]:
    """The posting rules that only amend entries (they post no money and book no line)."""
    return sorted(name for name, rule in posting_rules.rules().items() if rule.get("amends") and not rule.get("legs"))


def mapping_problems() -> list[dict]:
    """What keeps the mapping from booking every posting rule: [{txn_type, problem}], empty when none.

    - a posting rule with legs and no mapping (finance cannot book it);
    - a mapping whose debit lines and credit lines do not add up to the same expression;
    - a mapping line that is not a GL account number, a side and a readable amount expression.
    """
    found = []
    maps = mapping()
    for name in money_rules():
        if not maps.get(name):
            found.append({"txn_type": name, "problem": "posting rule without a GL mapping"})
    for name, lines in sorted(maps.items()):
        totals: dict[str, int] = {}
        readable = True
        for line in lines or []:
            gl, side = str(line.get("gl", "")), line.get("side")
            if not gl.isdigit() or side not in SIDES:
                found.append({"txn_type": name, "problem": f"line {line} needs a GL account number and a side"})
                readable = False
                continue
            try:
                parts = posting_rules.terms(line.get("amount", ""))
            except posting_rules.RuleError as exc:
                found.append({"txn_type": name, "problem": str(exc)})
                readable = False
                continue
            for term, factor in parts.items():
                totals[term] = totals.get(term, 0) + (factor if side == "debit" else -factor)
        uneven = sorted(term for term, value in totals.items() if value)
        if readable and uneven:
            found.append({"txn_type": name, "problem": f"debit and credit lines differ in {', '.join(uneven)}"})
    return found


def gl_accounts_used() -> list[str]:
    return sorted({str(line["gl"]) for lines in mapping().values() for line in lines or []})


# --- transactions as postings --------------------------------------------------------------------

_currencies: dict[str, str] = {}


def merchant_currency(merchant_id: str) -> str:
    """The currency of the merchant's terms (cached for the life of the process)."""
    if merchant_id not in _currencies:
        _currencies[merchant_id] = terms.currency_of(merchant_id) if accounts.valid_id(merchant_id) else money.DEFAULT_CURRENCY
    return _currencies[merchant_id]


def currency_of(txn: dict) -> str:
    """The currency of a transaction's amounts: its own, else its merchant's."""
    return txn.get("currency") or merchant_currency(txn.get("merchant_id") or "")


def amounts_of(txn: dict) -> dict[str, int]:
    """The amounts a transaction row carries (every attribute in minor units)."""
    return {name: value for name, value in txn.items() if money.is_minor(value)}


def postings_of(txn: dict) -> list[dict]:
    """What the mapping books for one transaction row: one posting, or one per currency of a settlement."""
    day = str(txn.get("posted_at", ""))[:10]
    if txn.get("nets") is not None and "net" not in txn:
        return [{"txn_ref": txn["txn_ref"], "txn_type": txn["txn_type"], "account": txn.get("account_id", ""),
                 "amounts": {"net": int(item["net"])}, "currency": item["currency"], "day": day}
                for item in txn.get("nets") or []]
    return [{"txn_ref": txn["txn_ref"], "txn_type": txn["txn_type"], "account": txn.get("account_id", ""),
             "amounts": amounts_of(txn), "currency": currency_of(txn), "day": day}]


def lines_for(posting: dict) -> list[dict]:
    """The journal lines of one posting, numbered as the GL export numbers them.

    Lines of zero are left out (a capture without a fee books no fee line). A posting of a type
    without a mapping is one unmapped line; one whose amounts the mapping cannot read raises
    JournalError naming it.
    """
    rules = mapping().get(posting["txn_type"])
    if not rules:
        return [{"line_id": f"{posting['txn_ref']}:unmapped", "unmapped": True, "txn_ref": posting["txn_ref"],
                 "txn_type": posting["txn_type"], "account": posting["account"], "currency": posting["currency"],
                 "day": posting["day"]}]
    out = []
    for number, rule in enumerate(rules, 1):
        try:
            amount = posting_rules.evaluate(rule["amount"], posting["amounts"])
        except posting_rules.RuleError as exc:
            raise JournalError(f"{posting['txn_ref']}: {exc}", [{"txn_ref": posting["txn_ref"],
                                                                  "txn_type": posting["txn_type"],
                                                                  "problem": str(exc)}]) from None
        if amount == 0:
            continue
        out.append({"line_id": f"{posting['txn_ref']}:{posting['currency']}:{number}", "txn_ref": posting["txn_ref"],
                    "txn_type": posting["txn_type"], "account": posting["account"], "gl_account": str(rule["gl"]),
                    "side": rule["side"], "amount": amount, "currency": posting["currency"], "day": posting["day"]})
    return out


def books_nothing(txn: dict) -> bool:
    """A transaction that moves no money: an amendment through the maintenance path, or one not posted."""
    return txn.get("txn_type") in amending_rules() or txn.get("status", "posted") != "posted"


def lines_of(txn: dict) -> list[dict]:
    if books_nothing(txn):
        return []
    return [line for posting in postings_of(txn) for line in lines_for(posting)]


def lines_of_all(txns: list[dict]) -> tuple[list[dict], list[dict]]:
    """(lines, problems) of many transactions; a transaction the mapping cannot read is a problem, not a line."""
    lines, problems = [], []
    for txn in txns:
        try:
            lines += lines_of(txn)
        except JournalError as exc:
            problems += exc.problems
    return sorted(lines, key=lambda line: line["line_id"]), problems


# --- reading the ledger by day -------------------------------------------------------------------

def ledger_keys(rows: list[dict] | None = None) -> list[str]:
    """Every `account_id` a transaction row can have: the merchant accounts, the merchants (their
    settlements) and the platform, from the balances rows."""
    keys = set()
    for row in rows if rows is not None else ledger_read.balance_rows():
        if row.get("account"):
            keys.add(row["account"])
        if row.get("merchant_id"):
            keys.add(row["merchant_id"])
    return sorted(keys)


def transactions_between(first: str, last: str, keys: list[str] | None = None) -> list[dict]:
    """The transactions posted from the start of `first` to the end of `last` (UTC days), oldest first."""
    found: dict[str, dict] = {}
    for key in keys if keys is not None else ledger_keys():
        for txn in ledger_read.transactions_for_account(key, since=first, until=last):
            found[txn["txn_ref"]] = txn
    return sorted(found.values(), key=lambda txn: (txn.get("posted_at", ""), txn["txn_ref"]))


def transactions_on(day: str, keys: list[str] | None = None) -> list[dict]:
    return transactions_between(day, day, keys)


def gl_lines(day: str) -> list[dict]:
    """What ll-gl-export booked for a day (`gl_journal`), in line order."""
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.GL_JOURNAL_TABLE, "KeyConditionExpression": "#d = :d",
                     "ExpressionAttributeNames": {"#d": "day"}, "ExpressionAttributeValues": {":d": {"S": day}},
                     "ConsistentRead": True}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda line: line["line_id"])


# --- totals ---------------------------------------------------------------------------------------

def totals_by_account(lines: list[dict]) -> dict[tuple[str, str], dict]:
    """{(gl_account, currency): {"debit", "credit", "lines"}} of the mapped lines."""
    out: dict[tuple[str, str], dict] = {}
    for line in lines:
        if line.get("unmapped"):
            continue
        row = out.setdefault((line["gl_account"], line["currency"]), {"debit": 0, "credit": 0, "lines": 0})
        row[line["side"]] += int(line["amount"])
        row["lines"] += 1
    return dict(sorted(out.items()))


def totals_by_type(lines: list[dict]) -> dict[tuple[str, str], dict]:
    """{(txn_type, currency): {"transactions", "lines", "debit", "credit"}}."""
    out: dict[tuple[str, str], dict] = {}
    seen: dict[tuple[str, str], set] = {}
    for line in lines:
        key = (line["txn_type"], line["currency"])
        row = out.setdefault(key, {"transactions": 0, "lines": 0, "debit": 0, "credit": 0})
        refs = seen.setdefault(key, set())
        if line["txn_ref"] not in refs:
            refs.add(line["txn_ref"])
            row["transactions"] += 1
        if line.get("unmapped"):
            continue
        row["lines"] += 1
        row[line["side"]] += int(line["amount"])
    return dict(sorted(out.items()))


def out_of_balance(lines: list[dict]) -> dict[str, int]:
    """{currency: debits less credits} for every currency whose mapped lines do not balance."""
    per_currency: dict[str, int] = {}
    for line in lines:
        if line.get("unmapped"):
            continue
        sign = 1 if line["side"] == "debit" else -1
        per_currency[line["currency"]] = per_currency.get(line["currency"], 0) + sign * int(line["amount"])
    return {currency: value for currency, value in sorted(per_currency.items()) if value}


def unmapped_types(lines: list[dict]) -> dict[str, int]:
    """{txn_type: transactions} of the unmapped lines."""
    out: dict[str, int] = {}
    for line in lines:
        if line.get("unmapped"):
            out[line["txn_type"]] = out.get(line["txn_type"], 0) + 1
    return dict(sorted(out.items()))


def digest(lines: list[dict]) -> str:
    """A fingerprint of what was booked: changes when any line is added, removed or changed."""
    material = [[line["line_id"], line.get("gl_account", ""), line.get("side", ""), line.get("amount", 0),
                 line["currency"]] for line in sorted(lines, key=lambda line: line["line_id"])]
    return hashlib.sha256(json.dumps(material, separators=(",", ":")).encode()).hexdigest()


# --- comparing with the GL export ----------------------------------------------------------------

def compare(ledger: list[dict], gl: list[dict]) -> list[dict]:
    """Line by line, what the ledger books for a day against what ll-gl-export booked.

    problem   missing_in_gl       the ledger books the line, the GL journal does not have it
              missing_in_ledger   the GL journal has a line no ledger transaction of the day books
              differs             same line id, another GL account, side, amount or currency
              unmapped_in_gl      the GL export could not book the transaction
    """
    ours = {line["line_id"]: line for line in ledger}
    theirs = {line["line_id"]: line for line in gl}
    out = []
    for line_id in sorted(set(ours) | set(theirs)):
        mine, other = ours.get(line_id), theirs.get(line_id)
        base = mine or other
        row = {"line_id": line_id, "txn_ref": base["txn_ref"], "txn_type": base["txn_type"],
               "gl_account": base.get("gl_account", ""), "currency": base.get("currency", ""),
               "ledger_side": (mine or {}).get("side", ""), "ledger_amount": (mine or {}).get("amount"),
               "gl_side": (other or {}).get("side", ""), "gl_amount": (other or {}).get("amount")}
        if other is not None and other.get("unmapped"):
            if mine is None or not mine.get("unmapped"):
                out.append(dict(row, problem="unmapped_in_gl"))
            continue
        if mine is None:
            out.append(dict(row, problem="missing_in_ledger"))
        elif other is None:
            out.append(dict(row, problem="missing_in_gl"))
        elif any(mine.get(name) != other.get(name) for name in ("gl_account", "side", "currency")) \
                or int(mine.get("amount", 0)) != int(other.get("amount", 0)):
            out.append(dict(row, problem="differs", gl_account=f"{mine.get('gl_account')}/{other.get('gl_account')}"
                            if mine.get("gl_account") != other.get("gl_account") else row["gl_account"],
                            currency=f"{mine.get('currency')}/{other.get('currency')}"
                            if mine.get("currency") != other.get("currency") else row["currency"]))
    return out


# --- days and periods ----------------------------------------------------------------------------

def days(first: str, last: str) -> list[str]:
    start, end = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    return [(start + dt.timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def previous_day(day: str) -> str:
    return (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()


def period_days(period: str) -> list[str]:
    """'2027-04' -> every day of April 2027."""
    year, month = (int(part) for part in period.split("-"))
    first = dt.date(year, month, 1)
    following = dt.date(year + (month == 12), month % 12 + 1, 1)
    return days(first.isoformat(), (following - dt.timedelta(days=1)).isoformat())


def previous_period(period: str) -> str:
    year, month = (int(part) for part in period.split("-"))
    return f"{year - (month == 1)}-{(month - 2) % 12 + 1:02d}"


# --- printing ------------------------------------------------------------------------------------

def shown(minor) -> str:
    """An amount in minor units as a report prints it (a decimal amount); empty for no amount."""
    if minor is None or minor == "":
        return ""
    return money.format_minor(int(minor))
