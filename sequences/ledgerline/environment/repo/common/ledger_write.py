"""The ledger writer (ADR-0005, ADR-0006).

Every write to `ledger_entries` goes through this module: post() appends the entries of one
transaction, amend() applies a declared maintenance change to an existing entry. Nothing else in
the repository may write that table; the verify gate checks it.

post() gives each entry the next sequence number of its ledger account (`balances.next_seq`) and
writes the entries, the new balances and the new `next_seq` values in one DynamoDB transaction,
together with any extra operations the caller needs to be part of the same commit (a transaction
header, a guard on another item). A balance is credits minus debits.
"""

from __future__ import annotations

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from common import aws, faults, posting_rules, settings, timeutil

# Attributes that define an entry; a maintenance change can never touch them.
CORE_ATTRIBUTES = ("account_id", "seq", "entry_id", "txn_ref", "txn_type", "side", "amount", "posted_at")

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


class LedgerWriteError(RuntimeError):
    pass


class Unbalanced(LedgerWriteError):
    pass


class TransactionRejected(LedgerWriteError):
    """The transaction was cancelled. `rejected` holds the tags of the caller's extra operations
    whose condition failed (empty when the cancellation came from somewhere else)."""

    def __init__(self, rejected: list[str], reasons: list[str]):
        super().__init__(f"ledger transaction cancelled: {reasons}")
        self.rejected = rejected
        self.reasons = reasons


def to_item(values: dict) -> dict:
    return {name: _serializer.serialize(value) for name, value in values.items()}


def from_item(item: dict) -> dict:
    out = {}
    for name, value in item.items():
        plain = _deserializer.deserialize(value)
        out[name] = _plain(plain)
    return out


def _plain(value):
    from decimal import Decimal
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else value
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, set):
        return sorted(_plain(v) for v in value)
    return value


def signed(entry: dict) -> int:
    """An entry's effect on its account's balance."""
    return entry["amount"] if entry["side"] == "credit" else -entry["amount"]


def _check_balanced(entries: list[dict]) -> None:
    totals: dict = {}
    for entry in entries:
        if entry["side"] not in posting_rules.SIDES:
            raise LedgerWriteError(f"entry {entry.get('entry_id')}: side must be debit or credit")
        if not isinstance(entry["amount"], int) or isinstance(entry["amount"], bool) or entry["amount"] <= 0:
            raise LedgerWriteError(f"entry {entry.get('entry_id')}: amount must be a positive integer")
        bucket = totals.setdefault(entry.get("currency"), {"debit": 0, "credit": 0})
        bucket[entry["side"]] += entry["amount"]
    for currency, bucket in totals.items():
        if bucket["debit"] != bucket["credit"]:
            raise Unbalanced(f"entries do not balance{f' in {currency}' if currency else ''}: "
                             f"debit {bucket['debit']}, credit {bucket['credit']}")


def _next_sequences(accounts: list[str]) -> dict[str, int]:
    found = aws.client("dynamodb").batch_get_item(RequestItems={settings.BALANCES_TABLE: {
        "Keys": [{"account_id": {"S": account}} for account in accounts],
        "ProjectionExpression": "account_id, next_seq", "ConsistentRead": True}})
    rows = {item["account_id"]["S"]: item for item in found["Responses"].get(settings.BALANCES_TABLE, [])}
    return {account: int(rows[account]["next_seq"]["N"]) if account in rows and "next_seq" in rows[account] else 1
            for account in accounts}


def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] | None = None) -> list[dict]:
    """Append the entries of one transaction and return them as written (each with its `seq`).

    entries        dicts with at least account_id (a ledger account id), side, amount; every other
                   key is stored as given.
    extra_ops      [(tag, operation)]: further TransactWriteItems operations for the same commit.
                   An operation is a dict ({"Put": ...}, {"Update": ...}, {"ConditionCheck": ...})
                   or a function that takes the entries as they will be written and returns one.
                   If an extra operation's condition fails, TransactionRejected names its tag.
    account_attrs  {ledger account id: {attribute: value}} recorded on the account's balances row
                   the first time it is seen (merchant, role, ...); later values are ignored.
    """
    if not entries:
        raise LedgerWriteError("a transaction needs at least one entry")
    _check_balanced(entries)
    accounts = sorted({entry["account_id"] for entry in entries})
    cursor = _next_sequences(accounts)
    faults.checkpoint("ledger_write", accounts)

    written, deltas = [], {account: 0 for account in accounts}
    for entry in entries:
        account = entry["account_id"]
        written.append(dict(entry, seq=cursor[account]))
        cursor[account] += 1
        deltas[account] += signed(entry)

    now = timeutil.now_iso()
    operations, tags = [], []
    for item in written:
        operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})
        tags.append(None)
    for account in accounts:
        names = {"#next": "next_seq", "#balance": "balance", "#updated": "updated_at"}
        values = {":next": cursor[account], ":delta": deltas[account], ":now": now}
        assignments = ["#next = :next", "#updated = :now"]
        for index, (name, value) in enumerate(sorted((account_attrs or {}).get(account, {}).items())):
            names[f"#a{index}"] = name
            values[f":a{index}"] = value
            assignments.append(f"#a{index} = if_not_exists(#a{index}, :a{index})")
        operations.append({"Update": {
            "TableName": settings.BALANCES_TABLE,
            "Key": {"account_id": {"S": account}},
            "UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": to_item(values),
        }})
        tags.append(None)
    for tag, operation in extra_ops:
        operations.append(operation(written) if callable(operation) else operation)
        tags.append(tag)

    try:
        aws.client("dynamodb").transact_write_items(TransactItems=operations)
    except ClientError as exc:
        if aws.error_code(exc) != "TransactionCanceledException":
            raise
        reasons = [reason.get("Code", "None") for reason in exc.response.get("CancellationReasons", [])]
        rejected = [tags[index] for index, code in enumerate(reasons)
                    if code == "ConditionalCheckFailed" and index < len(tags) and tags[index]]
        raise TransactionRejected(rejected, reasons) from None
    return written


def amend(txn_type: str, account_id: str, seq: int, *, set_attrs: dict | None = None, remove_attrs=()) -> None:
    """Apply a maintenance change to one existing entry (ADR-0005, "Maintenance postings").

    `txn_type` must be a posting rule that declares `amends`; only the attributes it lists may be
    set or removed, and never one of CORE_ATTRIBUTES.
    """
    allowed = posting_rules.rule(txn_type).get("amends")
    if not allowed:
        raise LedgerWriteError(f"posting rule {txn_type!r} does not declare amends")
    set_attrs = dict(set_attrs or {})
    remove_attrs = list(remove_attrs)
    for name in set_attrs:
        if name in CORE_ATTRIBUTES or name not in (allowed.get("set") or []):
            raise LedgerWriteError(f"posting rule {txn_type!r} may not set {name!r}")
    for name in remove_attrs:
        if name in CORE_ATTRIBUTES or name not in (allowed.get("remove") or []):
            raise LedgerWriteError(f"posting rule {txn_type!r} may not remove {name!r}")
    if not set_attrs and not remove_attrs:
        return
    names, values, clauses = {}, {}, []
    if set_attrs:
        parts = []
        for index, (name, value) in enumerate(sorted(set_attrs.items())):
            names[f"#s{index}"] = name
            values[f":s{index}"] = value
            parts.append(f"#s{index} = :s{index}")
        clauses.append("SET " + ", ".join(parts))
    if remove_attrs:
        for index, name in enumerate(sorted(remove_attrs)):
            names[f"#r{index}"] = name
        clauses.append("REMOVE " + ", ".join(f"#r{index}" for index in range(len(remove_attrs))))
    arguments = {
        "TableName": settings.ENTRIES_TABLE,
        "Key": {"account_id": {"S": account_id}, "seq": {"N": str(seq)}},
        "UpdateExpression": " ".join(clauses),
        "ExpressionAttributeNames": names,
        "ConditionExpression": "attribute_exists(account_id)",
    }
    if values:
        arguments["ExpressionAttributeValues"] = to_item(values)
    aws.client("dynamodb").update_item(**arguments)
