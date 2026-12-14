"""What the ledger says about a processor charge or dispute (ADR-0017, docs/runbooks/processor-chargebacks.md).

Shared by ll-processor-files and ll-risk-rules (packaged with it). No transaction type but the capture
is named: a refund type turns the capture rule's legs over; a dispute type has a leg on the role whose
ledger account suffix is `held`, and its stage is read from its legs (into `held`: held; out of
`held` back to a role the holds took it from: released; out anywhere else: lost). A dispute's
postings are the transaction rows of its capture's merchant account, at or after the capture, of a
dispute type, naming the capture (`capture_ref`) and, when they carry one, the dispute
(`dispute_id`): found whichever ledger accounts they moved.
"""

from __future__ import annotations

from common import accounts, aws, ledger_read, posting_rules, processor, terms
from common.ledger_write import from_item

# ll-processor-files' tables (deploy/components/processor.py); read here so that ll-risk-rules
# reads them as ll-processor-files writes them.
FILES_TABLE = "processor_files"
FEES_TABLE = "processor_fees"
DISPUTES_TABLE = "processor_disputes"
EXCEPTIONS_TABLE = "processor_exceptions"
OPEN_EXCEPTIONS = ("open", "investigating")

HELD_SUFFIX = "held"
CAPTURE = "capture"
HOLD, RELEASE, LOSS = "held", "released", "lost"


def held_role() -> str | None:
    return next((role for role, suffix in accounts.roles().items() if suffix == HELD_SUFFIX), None)


def dispute_stages() -> dict[str, str]:
    """dispute type -> its stage (held, released, lost); {} without a held role."""
    role = held_role()
    if role is None:
        return {}
    rules = posting_rules.rules()
    holding = {name: rule for name, rule in rules.items()
               if any(leg.get("role") == role and leg.get("side") == "credit" for leg in rule.get("legs") or ())}
    sources = {leg["role"] for rule in holding.values() for leg in rule.get("legs") or ()
               if leg.get("side") == "debit" and leg.get("role") != role}
    stages = {name: HOLD for name in holding}
    for name, rule in rules.items():
        legs = rule.get("legs") or ()
        if name in holding or not any(leg.get("role") == role and leg.get("side") == "debit" for leg in legs):
            continue
        back = any(leg.get("side") == "credit" and leg.get("role") in sources for leg in legs)
        stages[name] = RELEASE if back else LOSS
    return dict(sorted(stages.items()))


def refund_types() -> list[str]:
    """Types whose legs turn the capture rule's legs over."""
    try:
        capture_legs = [(leg["role"], leg["side"]) for leg in posting_rules.rule(CAPTURE).get("legs") or ()]
    except posting_rules.RuleError:
        return []
    other = {"debit": "credit", "credit": "debit"}
    out = []
    for name, rule in posting_rules.rules().items():
        legs = {(leg.get("role"), leg.get("side")) for leg in rule.get("legs") or ()}
        if name != CAPTURE and legs and all((role, other[side]) in legs for role, side in capture_legs):
            out.append(name)
    return sorted(out)


def capture_for_charge(charge_id: str) -> dict | None:
    """The capture of a processor charge (common/processor.py), or None."""
    if not isinstance(charge_id, str) or not charge_id.strip():
        return None
    return processor.capture_for_charge(charge_id.strip())


def capture_currency(capture: dict) -> str:
    """The capture's currency: as recorded on the transaction, else its merchant's terms currency."""
    return str(capture.get("currency") or terms.currency_of(capture["merchant_id"]))


def dispute_postings(capture: dict, dispute_id: str | None = None) -> list[dict]:
    """The dispute postings of one capture (of one dispute, when its id is given), oldest first,
    each with its `stage`."""
    stages = dispute_stages()
    if not stages:
        return []
    out = []
    for txn in ledger_read.transactions_for_account(capture["account_id"], since=capture["posted_at"]):
        stage = stages.get(txn.get("txn_type"))
        if stage is None or txn.get("capture_ref") != capture["txn_ref"]:
            continue
        if dispute_id and txn.get("dispute_id") and txn["dispute_id"] != dispute_id:
            continue
        out.append(dict(txn, stage=stage))
    return sorted(out, key=lambda txn: (txn.get("posted_at", ""), txn["txn_ref"]))


def held_now(postings: list[dict]) -> int:
    """What the postings hold now, in minor units: held less released and given up."""
    held = sum(int(txn.get("amount") or 0) for txn in postings if txn["stage"] == HOLD)
    out = sum(int(txn.get("amount") or 0) for txn in postings if txn["stage"] in (RELEASE, LOSS))
    return held - out


def activity(account_id: str, since: str, until: str) -> dict:
    """What a merchant account did between two days (inclusive): captures, refunds, dispute holds."""
    refunds, stages = set(refund_types()), dispute_stages()
    out = {"captures": 0, "refunds": 0, "dispute_holds": 0, "disputes": []}
    for txn in ledger_read.transactions_for_account(account_id, since=since, until=until):
        kind = txn.get("txn_type")
        if kind == CAPTURE:
            out["captures"] += 1
        elif kind in refunds:
            out["refunds"] += 1
        elif stages.get(kind) == HOLD:
            out["dispute_holds"] += 1
            out["disputes"].append(txn.get("dispute_id") or txn.get("capture_ref") or txn["txn_ref"])
    return out


def scan(table: str) -> list[dict]:
    """Every row of one of ll-processor-files' tables."""
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": table}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def reported_disputes(merchant_id: str | None = None) -> list[dict]:
    """The disputes the processor's dispute reports named (`processor_disputes`), matched to captures."""
    rows = scan(DISPUTES_TABLE)
    if merchant_id:
        rows = [row for row in rows if row.get("merchant_id") == merchant_id]
    return sorted(rows, key=lambda row: (row.get("opened_on", ""), row["dispute_id"]))


def open_exceptions(merchant_id: str | None = None) -> list[dict]:
    rows = [row for row in scan(EXCEPTIONS_TABLE) if row.get("status") in OPEN_EXCEPTIONS]
    if merchant_id:
        rows = [row for row in rows if row.get("merchant_id") == merchant_id]
    return sorted(rows, key=lambda row: (row.get("opened_at", ""), row["exception_id"]))
