"""Reading the files the payout rails exchange with us (docs/runbooks/payouts-bank-files.md).

Outbound, ll-payouts writes one payment file per rail and run (services/payouts/files.py); inbound,
each rail sends back an acknowledgement of every payment file and, later, the payments it could not
deliver. Inbound files arrive in s3://ll-bank-inbound/ under the rail's `inbound_prefix`
(contracts/payout_rails.yaml), then `acks/` or `returns/`:

    bank/acks/<run id>.txt          the bank's acknowledgement of runs/<run id>/bank.txt
    bank/returns/<YYYYMMDD>-<n>.txt the bank's returns of a day (several files a day are possible)
    wallet/acks/<run id>.xml        the wallet's result of importing runs/<run id>/wallet.xml
    wallet/returns/<YYYY-MM-DD>.xml credits the wallet reversed after importing them

Bank files are fixed-width, 100 characters a record, space padded, one record a line. Column
positions below are 1-based and inclusive, as the bank's specification gives them. Amounts are
decimal amounts as in our own payment file; they are read through common/money.py like every
amount. A file whose trailer does not agree with its records (count, total) is not used at all.

Nothing here touches AWS: parse() takes the text and the key, and returns what the file says and
what is wrong with it, for ll-payout-returns and for `ledgerctl payout-bank check`.
"""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field

from common import money

RECORD_LENGTH = 100
INBOUND_BUCKET = "ll-bank-inbound"
# What ll-payout-returns made of each delivered file: s3://ll-payout-files/bank-files/<key>.json
REPORT_PREFIX = "bank-files/"

# record type -> [(field, first column, last column)]
BANK_ACK_LAYOUT = {
    "HA": [("run_id", 3, 22), ("received_at", 23, 34)],
    "AK": [("ref", 3, 28), ("account_id", 29, 52), ("amount", 53, 67), ("currency", 68, 70), ("status", 71, 74),
           ("reason", 75, 78)],
    "TA": [("accepted", 3, 10), ("rejected", 11, 18), ("total_accepted", 19, 33)],
}
BANK_RETURNS_LAYOUT = {
    "HR": [("file_date", 3, 10), ("file_id", 11, 30)],
    "RT": [("ref", 3, 28), ("account_id", 29, 52), ("amount", 53, 67), ("currency", 68, 70), ("reason", 71, 74),
           ("returned_on", 75, 82), ("value_date", 83, 90)],
    "TR": [("count", 3, 10), ("total", 11, 25)],
}
# Our own payment file (services/payouts/files.py), 90 characters a record.
BANK_PAYMENT_LAYOUT = {
    "HD": [("run_id", 3, 90)],
    "PY": [("account_id", 3, 26), ("ref", 27, 52), ("amount", 53, 67), ("currency", 68, 70), ("run_id", 71, 90)],
    "TR": [("count", 3, 10), ("total", 11, 25)],
}

ACK_STATUSES = {"ACCP": "accepted", "RJCT": "rejected"}
WALLET_ACK_STATUSES = {"credited": "accepted", "rejected": "rejected"}


@dataclass
class Inbound:
    """One file as read: its kind (acks, returns, payments), rail, header fields, lines and problems."""
    key: str
    rail: str | None
    kind: str | None
    header: dict = field(default_factory=dict)
    lines: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def usable(self) -> bool:
        """A file with a problem outside its lines (layout, trailer) is not used; a line that cannot
        be read is reported and the other lines are used."""
        return self.kind is not None and not any(p.get("line") is None for p in self.problems)

    def problem(self, text: str, line: int | None = None) -> None:
        self.problems.append({"line": line, "problem": text})

    def as_dict(self) -> dict:
        return {"key": self.key, "rail": self.rail, "kind": self.kind, "header": self.header, "lines": self.lines,
                "problems": self.problems, "usable": self.usable}


def kind_of(key: str, prefix: str | None) -> str | None:
    rest = key[len(prefix):] if prefix and key.startswith(prefix) else key
    for kind in ("acks", "returns"):
        if rest.startswith(kind + "/"):
            return kind
    return None


def _fields(record: str, layout: list[tuple[str, int, int]]) -> dict:
    return {name: record[first - 1:last].strip() for name, first, last in layout}


def _amount(text: str) -> int:
    """A decimal amount from a file, in minor units (common/money.py)."""
    if not text:
        raise ValueError("no amount")
    return money.parse_major(text)


def _date(text: str) -> str:
    """YYYYMMDD or YYYY-MM-DD -> YYYY-MM-DD."""
    text = text.strip()
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return dt.date.fromisoformat(text).isoformat()


def _fixed_width(found: Inbound, text: str, layout: dict, header: str, detail: str, trailer: str,
                 width: int = RECORD_LENGTH) -> list[tuple[int, dict]]:
    """The detail records of a fixed-width file, after checking its frame (header first, trailer
    last, every record `width` characters)."""
    records = [line.rstrip("\r") for line in text.split("\n")]
    while records and not records[-1].strip():
        records.pop()
    if not records:
        found.problem("the file is empty")
        return []
    for number, record in enumerate(records, 1):
        if len(record) != width:
            found.problem(f"record {number} is {len(record)} characters, not {width}")
            return []
    if records[0][:2] != header:
        found.problem(f"the first record is not a {header} header")
        return []
    if records[-1][:2] != trailer:
        found.problem(f"the last record is not a {trailer} trailer")
        return []
    found.header = _fields(records[0], layout[header])
    found.header["trailer"] = _fields(records[-1], layout[trailer])
    details = []
    for number, record in enumerate(records[1:-1], 2):
        if record[:2] != detail:
            found.problem(f"record type {record[:2]!r} where {detail} records are expected", number)
            continue
        details.append((number, _fields(record, layout[detail])))
    return details


def _check_count_trailer(found: Inbound, what: str, total: int) -> None:
    """A TR trailer (count, total) against the lines read; skipped when a line could not be read."""
    trailer = found.header.pop("trailer")
    try:
        stated_count, stated_total = int(trailer["count"]), _amount(trailer["total"])
    except (ValueError, ArithmeticError):
        found.problem("the TR trailer cannot be read")
        return
    if not any(p["line"] for p in found.problems) and (stated_count != len(found.lines) or stated_total != total):
        found.problem(f"the trailer says {stated_count} {what} for {trailer['total']}; the records are "
                      f"{len(found.lines)} for {money.format_minor(total)}")


def parse_bank_ack(found: Inbound, text: str) -> None:
    details = _fixed_width(found, text, BANK_ACK_LAYOUT, "HA", "AK", "TA")
    if not found.header:
        return
    accepted_total, counts = 0, {"accepted": 0, "rejected": 0}
    for number, values in details:
        status = ACK_STATUSES.get(values["status"])
        if status is None:
            found.problem(f"status {values['status']!r} is neither ACCP nor RJCT", number)
            continue
        try:
            amount = _amount(values["amount"])
        except (ValueError, ArithmeticError) as exc:
            found.problem(f"amount {values['amount']!r} cannot be read: {exc}", number)
            continue
        counts[status] += 1
        if status == "accepted":
            accepted_total += amount
        found.lines.append({"line": number, "ref": values["ref"], "account_id": values["account_id"], "amount": amount,
                            "currency": values["currency"], "status": status, "reason": values["reason"] or None})
    trailer = found.header.pop("trailer")
    try:
        stated = {"accepted": int(trailer["accepted"]), "rejected": int(trailer["rejected"])}
        stated_total = _amount(trailer["total_accepted"])
    except (ValueError, ArithmeticError):
        found.problem("the TA trailer cannot be read")
        return
    if not any(p["line"] for p in found.problems) and (stated != counts or stated_total != accepted_total):
        found.problem(f"the trailer says {stated} with {trailer['total_accepted']} accepted; the records are {counts} "
                      f"with {money.format_minor(accepted_total)}")


def parse_bank_returns(found: Inbound, text: str) -> None:
    details = _fixed_width(found, text, BANK_RETURNS_LAYOUT, "HR", "RT", "TR")
    if not found.header:
        return
    total = 0
    for number, values in details:
        try:
            amount = _amount(values["amount"])
            returned_on = _date(values["returned_on"])
        except (ValueError, ArithmeticError) as exc:
            found.problem(f"record cannot be read: {exc}", number)
            continue
        if not values["reason"]:
            found.problem("a return without a reason code", number)
            continue
        total += amount
        found.lines.append({"line": number, "ref": values["ref"], "account_id": values["account_id"], "amount": amount,
                            "currency": values["currency"], "reason": values["reason"], "returned_on": returned_on,
                            "value_date": values["value_date"] or None})
    _check_count_trailer(found, "returns", total)


def _xml(found: Inbound, text: str, root_tag: str):
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        found.problem(f"not well-formed XML: {exc}")
        return None
    if root.tag != root_tag:
        found.problem(f"the root element is <{root.tag}>, not <{root_tag}>")
        return None
    return root


def parse_wallet_ack(found: Inbound, text: str) -> None:
    root = _xml(found, text, "batchResult")
    if root is None:
        return
    found.header = {"run_id": root.get("run", ""), "received_at": root.get("received", "")}
    for number, element in enumerate(root.findall("result"), 1):
        status = WALLET_ACK_STATUSES.get(element.get("status", ""))
        if status is None:
            found.problem(f"result status {element.get('status')!r} is neither credited nor rejected", number)
            continue
        try:
            amount = _amount((element.text or "").strip())
        except (ValueError, ArithmeticError) as exc:
            found.problem(f"amount {element.text!r} cannot be read: {exc}", number)
            continue
        found.lines.append({"line": number, "ref": element.get("ref", ""), "account_id": element.get("account", ""),
                            "amount": amount, "currency": element.get("currency", ""), "status": status,
                            "reason": element.get("reason") or None})


def parse_wallet_returns(found: Inbound, text: str) -> None:
    root = _xml(found, text, "walletReturns")
    if root is None:
        return
    found.header = {"file_date": root.get("date", "")}
    for number, element in enumerate(root.findall("return"), 1):
        try:
            amount = _amount((element.text or "").strip())
            returned_on = _date(element.get("returned") or root.get("date", ""))
        except (ValueError, ArithmeticError) as exc:
            found.problem(f"return cannot be read: {exc}", number)
            continue
        if not element.get("reason"):
            found.problem("a return without a reason code", number)
            continue
        found.lines.append({"line": number, "ref": element.get("ref", ""), "account_id": element.get("account", ""),
                            "amount": amount, "currency": element.get("currency", ""), "reason": element.get("reason"),
                            "returned_on": returned_on, "value_date": None})


PARSERS = {
    ("bank", "acks"): parse_bank_ack,
    ("bank", "returns"): parse_bank_returns,
    ("platform_wallet", "acks"): parse_wallet_ack,
    ("platform_wallet", "returns"): parse_wallet_returns,
}


def parse(key: str, text: str, rail: str | None, prefix: str | None) -> Inbound:
    """Read an inbound file. `rail` and `prefix` are the rail whose inbound prefix the key is under
    (services/payouts/rails.py inbound_rail()) and that prefix."""
    found = Inbound(key=key, rail=rail, kind=kind_of(key, prefix) if rail else None)
    parser = PARSERS.get((rail, found.kind))
    if parser is None:
        found.kind = None
        found.problem("not a file any rail sends: expected <rail prefix>acks/... or <rail prefix>returns/...")
        return found
    parser(found, text)
    return found


# --- our own payment files ------------------------------------------------------------------------------

def parse_payment_file(name: str, text: str) -> Inbound:
    """One of our payment files (bank.txt, wallet.xml) as lines with ref, account, amount, currency."""
    found = Inbound(key=name, rail="platform_wallet" if name.endswith(".xml") else "bank", kind="payments")
    if found.rail == "platform_wallet":
        root = _xml(found, text, "payoutBatch")
        if root is None:
            return found
        found.header = {"run_id": root.get("run", "")}
        for number, element in enumerate(root.findall("payout"), 1):
            try:
                amount = _amount((element.text or "").strip())
            except (ValueError, ArithmeticError) as exc:
                found.problem(f"amount {element.text!r} cannot be read: {exc}", number)
                continue
            found.lines.append({"line": number, "ref": element.get("ref", ""), "account_id": element.get("account", ""),
                                "amount": amount, "currency": element.get("currency", "")})
        return found
    details = _fixed_width(found, text, BANK_PAYMENT_LAYOUT, "HD", "PY", "TR", width=90)
    if not found.header:
        return found
    total = 0
    for number, values in details:
        try:
            amount = _amount(values["amount"])
        except (ValueError, ArithmeticError) as exc:
            found.problem(f"amount {values['amount']!r} cannot be read: {exc}", number)
            continue
        total += amount
        found.lines.append({"line": number, "ref": values["ref"], "account_id": values["account_id"], "amount": amount,
                            "currency": values["currency"]})
    _check_count_trailer(found, "payouts", total)
    return found


# --- writing inbound files (the rails' test environments; tests) ---------------------------------------

def _record(layout: list[tuple[str, int, int]], kind: str, values: dict, width: int = RECORD_LENGTH,
            right: tuple[str, ...] = ()) -> str:
    out = [" "] * width
    out[0:2] = kind
    for name, first, last in layout:
        size = last - first + 1
        text = str(values.get(name, ""))[:size]
        text = text.rjust(size) if name in right else text.ljust(size)
        out[first - 1:last] = text
    return "".join(out)


def bank_ack_text(run_id: str, received_at: dt.datetime, lines: list[dict]) -> str:
    """A bank acknowledgement: lines are {ref, account_id, amount, currency, status: accepted|rejected, reason}."""
    codes = {value: code for code, value in ACK_STATUSES.items()}
    records = [_record(BANK_ACK_LAYOUT["HA"], "HA", {"run_id": run_id, "received_at": received_at.strftime("%Y%m%d%H%M")})]
    accepted = [line for line in lines if line["status"] == "accepted"]
    for line in lines:
        records.append(_record(BANK_ACK_LAYOUT["AK"], "AK", dict(line, amount=money.format_minor(line["amount"]),
                                                                 status=codes[line["status"]], reason=line.get("reason") or ""),
                               right=("amount",)))
    records.append(_record(BANK_ACK_LAYOUT["TA"], "TA", {
        "accepted": len(accepted), "rejected": len(lines) - len(accepted),
        "total_accepted": money.format_minor(sum(line["amount"] for line in accepted))},
        right=("accepted", "rejected", "total_accepted")))
    return "\n".join(records) + "\n"


def bank_returns_text(file_date: dt.date, file_id: str, lines: list[dict]) -> str:
    """A bank returns file: lines are {ref, account_id, amount, currency, reason, returned_on, value_date?}."""
    records = [_record(BANK_RETURNS_LAYOUT["HR"], "HR", {"file_date": file_date.strftime("%Y%m%d"), "file_id": file_id})]
    for line in lines:
        records.append(_record(BANK_RETURNS_LAYOUT["RT"], "RT", dict(
            line, amount=money.format_minor(line["amount"]), returned_on=line["returned_on"].replace("-", ""),
            value_date=(line.get("value_date") or "").replace("-", "")), right=("amount",)))
    records.append(_record(BANK_RETURNS_LAYOUT["TR"], "TR", {
        "count": len(lines), "total": money.format_minor(sum(line["amount"] for line in lines))}, right=("count", "total")))
    return "\n".join(records) + "\n"


def wallet_ack_text(run_id: str, received_at: dt.datetime, lines: list[dict]) -> str:
    from xml.sax.saxutils import quoteattr
    parts = [f"<batchResult run={quoteattr(run_id)} received={quoteattr(received_at.strftime('%Y-%m-%dT%H:%M:%SZ'))}>"]
    for line in lines:
        status = "credited" if line["status"] == "accepted" else "rejected"
        reason = f" reason={quoteattr(line['reason'])}" if line.get("reason") else ""
        parts.append(f"  <result ref={quoteattr(line['ref'])} account={quoteattr(line['account_id'])} "
                     f"currency={quoteattr(line['currency'])} status={quoteattr(status)}{reason}>"
                     f"{money.format_minor(line['amount'])}</result>")
    parts.append("</batchResult>")
    return "\n".join(parts) + "\n"


def wallet_returns_text(file_date: dt.date, lines: list[dict]) -> str:
    from xml.sax.saxutils import quoteattr
    parts = [f"<walletReturns date={quoteattr(file_date.isoformat())}>"]
    for line in lines:
        parts.append(f"  <return ref={quoteattr(line['ref'])} account={quoteattr(line['account_id'])} "
                     f"currency={quoteattr(line['currency'])} reason={quoteattr(line['reason'])} "
                     f"returned={quoteattr(line['returned_on'])}>{money.format_minor(line['amount'])}</return>")
    parts.append("</walletReturns>")
    return "\n".join(parts) + "\n"
