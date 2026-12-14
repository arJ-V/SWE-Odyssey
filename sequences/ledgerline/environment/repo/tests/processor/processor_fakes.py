"""In-memory AWS for ll-processor-files, ll-risk-rules and their plugins: the payout fakes plus the
processor's and risk's tables, `BETWEEN`, newest-first and `Limit` queries, both functions in the
Lambda fake, and a ProcessorWorld that writes captures and the postings that name them as the poster
writes their transaction rows. `dispute_rules()` patches dispute rules and a `held` role in for one
test, so the reports are tested against rules that exist only in the test."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import sys
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO, REPO / "tests" / "payouts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
for _service in ("processor_files", "risk_rules"):
    if str(REPO / "services" / _service) not in sys.path:
        sys.path.append(str(REPO / "services" / _service))

import payout_fakes  # noqa: E402
from common import accounts, posting_rules, settings  # noqa: E402

for _table, _key in ((settings.RISK_SIGNALS_TABLE, ("signal_key", "window")), (settings.PROCESSOR_RECON_TABLE, ("charge_id", None)),
                     ("processor_files", ("file", None)), ("processor_fees", ("charge_id", None)),
                     ("processor_disputes", ("dispute_id", None)), ("processor_exceptions", ("exception_id", None)),
                     ("risk_alerts", ("alert_id", None)), ("risk_scores", ("merchant_id", "day"))):
    payout_fakes.KEYS.setdefault(_table, _key)
payout_fakes.INDEXES.setdefault((settings.TRANSACTIONS_TABLE, settings.TRANSACTIONS_BY_PROCESSOR_REF), ("processor_ref", None))
payout_fakes.INDEXES.setdefault(("risk_alerts", "by_subject"), ("subject", "window"))

BUCKET = settings.PROCESSOR_INBOUND_BUCKET
_BETWEEN = re.compile(r"(#?[A-Za-z_][A-Za-z0-9_]*) BETWEEN (:[A-Za-z0-9_]+) AND (:[A-Za-z0-9_]+)")


def _load(name: str, path: Path):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def processor_handler():
    return _load("processor_files_handler_under_test", REPO / "services" / "processor_files" / "handler.py")


def risk_handler():
    return _load("risk_rules_handler_under_test", REPO / "services" / "risk_rules" / "handler.py")


class ProcessorDynamoDB(payout_fakes.FakeDynamoDB):
    """Also reads `BETWEEN` in key conditions, ScanIndexForward=False and Limit."""

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ScanIndexForward=True, Limit=None,
              **kwargs):
        condition = _BETWEEN.sub(r"\1 >= \2 AND \1 <= \3", KeyConditionExpression)
        if ScanIndexForward and Limit is None:
            return super().query(TableName, condition, ExpressionAttributeValues, **kwargs)
        items, start = [], None
        while True:
            page = super().query(TableName, condition, ExpressionAttributeValues, ExclusiveStartKey=start, **kwargs)
            items += page["Items"]
            start = page.get("LastEvaluatedKey")
            if not start:
                break
        if not ScanIndexForward:
            items.reverse()
        return {"Items": items[:Limit] if Limit else items}


class ProcessorLambda(payout_fakes.FakeLambda):
    """Runs ll-processor-files and ll-risk-rules (and the payout functions) in this process."""

    HANDLERS = {"ll-processor-files": processor_handler, "ll-risk-rules": risk_handler}

    def invoke(self, FunctionName, Payload=b"{}", **kwargs):
        if FunctionName not in self.HANDLERS:
            return super().invoke(FunctionName, Payload=Payload, **kwargs)
        event = json.loads(Payload)
        self.calls.append((FunctionName, event))
        try:
            answer, failed = self.HANDLERS[FunctionName]().lambda_handler(event, None), None
        except Exception as exc:          # the function failed: Lambda reports it, it does not raise
            answer, failed = {"errorMessage": str(exc), "errorType": type(exc).__name__}, "Unhandled"
        out = {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(answer, default=str).encode())}
        if failed:
            out["FunctionError"] = failed
        return out


DISPUTE_ROLE = {"merchant_held": "held"}
DISPUTE_RULES = {
    "example_hold": {"description": "test", "legs": [{"role": "merchant_pending", "side": "debit", "amount": "amount"},
                                                     {"role": "merchant_held", "side": "credit", "amount": "amount"}]},
    "example_release": {"description": "test", "legs": [{"role": "merchant_held", "side": "debit", "amount": "amount"},
                                                        {"role": "merchant_pending", "side": "credit", "amount": "amount"}]},
    "example_loss": {"description": "test", "legs": [{"role": "merchant_held", "side": "debit", "amount": "amount"},
                                                     {"role": "processor_clearing", "side": "credit", "amount": "amount"},
                                                     {"role": "merchant_pending", "side": "debit", "amount": "fee"},
                                                     {"role": "platform_fees", "side": "credit", "amount": "fee"}]},
}
REFUND_RULE = {"example_reversal": {"description": "test", "legs": [
    {"role": "processor_clearing", "side": "credit", "amount": "gross"},
    {"role": "merchant_pending", "side": "debit", "amount": "gross - fee"},
    {"role": "platform_fees", "side": "debit", "amount": "fee"}]}}


@contextlib.contextmanager
def extra_rules(rules: dict, roles: dict | None = None):
    """The base's posting rules and roles with `rules` (and `roles`) added, for one test."""
    base_rules, base_roles = posting_rules.rules(), accounts.roles()
    with mock.patch.object(posting_rules, "rules", lambda: dict(base_rules, **rules)), \
            mock.patch.object(accounts, "roles", lambda: dict(base_roles, **(roles or {}))):
        yield


def dispute_rules():
    return extra_rules(DISPUTE_RULES, DISPUTE_ROLE)


@contextlib.contextmanager
def no_held_role():
    """The posting rules without a `held` role and the rules that use it (the base's shape)."""
    base_rules, base_roles = posting_rules.rules(), accounts.roles()
    held = {role for role, suffix in base_roles.items() if suffix == "held"}
    rules = {name: rule for name, rule in base_rules.items()
             if not any(leg.get("role") in held for leg in rule.get("legs") or ())}
    roles = {role: suffix for role, suffix in base_roles.items() if role not in held}
    with mock.patch.object(posting_rules, "rules", lambda: rules), mock.patch.object(accounts, "roles", lambda: roles):
        yield


class ProcessorWorld(payout_fakes.World):
    def __init__(self):
        super().__init__()
        from common import aws
        self.dynamodb, self.lambda_ = ProcessorDynamoDB(), ProcessorLambda()
        aws._clients.update({"dynamodb": self.dynamodb, "lambda": self.lambda_})
        self._ref = 0

    def ref(self, prefix: str) -> str:
        self._ref += 1
        return f"{prefix}_{self._ref:020d}"

    def capture(self, account: str, merchant_id: str, gross: int, posted_at: str, *, fee: int | None = None,
                charge: str | None = None, currency: str | None = None) -> dict:
        """A capture's transaction row as the poster writes it (entries are not needed here)."""
        fee = gross * 15 // 1000 if fee is None else fee
        row = {"txn_ref": self.ref("cap"), "txn_type": "capture", "merchant_id": merchant_id, "account_id": account,
               "client_ref": f"test-{self._ref}", "amount": gross, "fee": fee, "posted_at": posted_at, "status": "posted"}
        if charge:
            row["processor_ref"] = charge
        if currency:
            row["currency"] = currency
        self.dynamodb.put(settings.TRANSACTIONS_TABLE, row)
        return row

    def posting(self, capture: dict, txn_type: str, amount: int, posted_at: str, *, dispute_id: str | None = None,
                **extra) -> dict:
        """A posting that names its capture (refunds, dispute postings), as a transaction row."""
        row = {"txn_ref": self.ref(txn_type[:3]), "txn_type": txn_type, "merchant_id": capture["merchant_id"],
               "account_id": capture["account_id"], "client_ref": f"{txn_type}-{self._ref}", "amount": amount,
               "posted_at": posted_at, "status": "posted", "capture_ref": capture["txn_ref"], **extra}
        if dispute_id:
            row["dispute_id"] = dispute_id
        self.dynamodb.put(settings.TRANSACTIONS_TABLE, row)
        return row

    def drop(self, key: str, body: str) -> dict:
        """The processor drops a file: stored in S3, then ll-processor-files is notified."""
        self.s3.put_object(Bucket=BUCKET, Key=key, Body=body.encode())
        event = {"Records": [{"s3": {"bucket": {"name": BUCKET}, "object": {"key": key}}}]}
        return processor_handler().lambda_handler(event, None)["reports"][0]

    def signal(self, identity: str, window: str, merchants: list[str], amount: int, *, prefix: str = "payer:",
               expires_at: int = 1900000000) -> dict:
        """One hourly window of ll-risk-feed (payments = number of merchants listed, one per payment)."""
        key = (settings.RISK_SIGNALS_TABLE, f"{prefix}{identity}", window)
        row = self.dynamodb.tables[settings.RISK_SIGNALS_TABLE].get(key[1:]) or {
            "signal_key": key[1], "window": window, "payments": 0, "amount": 0, "merchants": []}
        row = dict(row, payments=int(row["payments"]) + len(merchants), amount=int(row["amount"]) + amount,
                   merchants=list(row["merchants"]) + list(merchants), expires_at=expires_at)
        self.dynamodb.put(settings.RISK_SIGNALS_TABLE, row)
        return row

    def row(self, table: str, *key) -> dict | None:
        return self.dynamodb.row(table, *key)


def fee_file(lines: list[dict]) -> str:
    import processor_formats
    return processor_formats.write("fees/", lines)


def dispute_file(lines: list[dict]) -> str:
    import processor_formats
    return processor_formats.write("disputes/", lines)


def ledgerctl(*argv: str) -> tuple[int, str, str]:
    """Run bin/ledgerctl in this process (its plugins against the fakes)."""
    if "ledgerctl_processor_under_test" not in sys.modules:
        import importlib.machinery
        loader = importlib.machinery.SourceFileLoader("ledgerctl_processor_under_test", str(REPO / "bin" / "ledgerctl"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        sys.modules[loader.name] = module
    module = sys.modules["ledgerctl_processor_under_test"]
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = module.main(list(argv))
        except SystemExit as exc:
            status = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            if not isinstance(exc.code, int) and exc.code is not None:
                print(exc.code, file=sys.stderr)
    return status, out.getvalue(), err.getvalue()
