"""A ledger in memory for finance's reports: the payout fakes (tests/payouts/payout_fakes.py: DynamoDB,
S3, SQS) with the GL journal and finance_periods, a Lambda fake that also runs ll-finance-reports,
and a FinanceWorld that posts captures, settlements and payouts the way the poster and settlement
write them. Every event it would publish is booked by ll-gl-export's own code
(services/gl_export/handler.py, record()), so the GL journal in these tests is the GL export's.
"""

from __future__ import annotations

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
if str(REPO / "services" / "finance_reports") not in sys.path:
    sys.path.append(str(REPO / "services" / "finance_reports"))

import payout_fakes  # noqa: E402
from common import accounts, fees, journal, posting_rules, settings, terms, timeutil  # noqa: E402

payout_fakes.KEYS.setdefault(settings.GL_JOURNAL_TABLE, ("day", "line_id"))
payout_fakes.KEYS.setdefault("finance_periods", ("period", None))


def _load(name: str, path: Path):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def gl_export():
    return _load("gl_export_handler_under_test", REPO / "services" / "gl_export" / "handler.py")


def finance_handler():
    return _load("finance_reports_handler_under_test", REPO / "services" / "finance_reports" / "handler.py")


_BETWEEN = re.compile(r"(#?[A-Za-z_][A-Za-z0-9_]*) BETWEEN (:[A-Za-z0-9_]+) AND (:[A-Za-z0-9_]+)")


class FinanceDynamoDB(payout_fakes.FakeDynamoDB):
    """The payout fakes' DynamoDB, also reading `a BETWEEN :x AND :y` in key conditions
    (common/ledger_read.transactions_for_account asks for a day that way)."""

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, **kwargs):
        condition = _BETWEEN.sub(r"\1 >= \2 AND \1 <= \3", KeyConditionExpression)
        return super().query(TableName, condition, ExpressionAttributeValues, **kwargs)


class FinanceLambda(payout_fakes.FakeLambda):
    """Runs ll-finance-reports (and the payout functions) in this process."""

    def invoke(self, FunctionName, Payload=b"{}", **kwargs):
        if FunctionName != "ll-finance-reports":
            return super().invoke(FunctionName, Payload=Payload, **kwargs)
        event = json.loads(Payload)
        self.calls.append((FunctionName, event))
        try:
            answer, failed = finance_handler().lambda_handler(event, None), None
        except Exception as exc:          # the function failed: Lambda reports it, it does not raise
            answer, failed = {"errorMessage": str(exc), "errorType": type(exc).__name__}, "Unhandled"
        out = {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(answer, default=str).encode())}
        if failed:
            out["FunctionError"] = failed
        return out


class FinanceWorld(payout_fakes.World):
    def __init__(self):
        super().__init__()
        from common import aws
        self.dynamodb, self.lambda_ = FinanceDynamoDB(), FinanceLambda()
        aws._clients.update({"dynamodb": self.dynamodb, "lambda": self.lambda_})
        journal._currencies.clear()
        self._refs = 0

    def uninstall(self) -> None:
        journal._currencies.clear()
        super().uninstall()

    # --- the ledger ------------------------------------------------------------------------------
    def ref(self, prefix: str) -> str:
        self._refs += 1
        return f"{prefix}_{self._refs:020d}"

    def open_account(self, account: str, merchant_id: str, **extra) -> None:
        """The balances rows a ledger account family gets with its first posting."""
        for role, ledger_account in accounts.family(account).items():
            row = self.dynamodb.row(settings.BALANCES_TABLE, ledger_account) or {"account_id": ledger_account,
                                                                                 "balance": 0, "next_seq": 1}
            row.update(merchant_id=merchant_id, account=account, role=role, **extra)
            self.dynamodb.put(settings.BALANCES_TABLE, row)

    def _post(self, txn: dict, legs: list[dict], account: str, merchant_id: str, posted_at: str, **on_pending) -> list[dict]:
        self.open_account(account, merchant_id)
        written = []
        for leg in legs:
            ledger_account = accounts.ledger_account(account, leg["role"])
            extra = dict(on_pending) if leg["role"] == "merchant_pending" else {}
            if txn.get("client_ref"):
                extra["client_ref"] = txn["client_ref"]
            written.append(self.entry(ledger_account, txn["txn_ref"], txn["txn_type"], leg["side"], leg["amount"], posted_at,
                                      leg=leg["role"], merchant_id=merchant_id, account=account, **extra))
            row = self.dynamodb.row(settings.BALANCES_TABLE, ledger_account)
            sign = 1 if leg["side"] == "credit" else -1
            row.update(balance=int(row.get("balance", 0)) + sign * leg["amount"], next_seq=int(row.get("next_seq", 1)) + 1)
            self.dynamodb.put(settings.BALANCES_TABLE, row)
        self.dynamodb.put(settings.TRANSACTIONS_TABLE, txn)
        return written

    def capture(self, account: str, merchant_id: str, gross: int, posted_at: str, *, book: bool = True,
                payer: str = "pyr_example_0001", txn_ref: str | None = None) -> dict:
        fee = fees.fee_for(gross, terms.lookup(merchant_id) or terms.defaults())
        txn = {"txn_ref": txn_ref or self.ref("cap"), "txn_type": "capture", "merchant_id": merchant_id,
               "account_id": account, "client_ref": f"order-{self._refs}", "amount": gross, "fee": fee,
               "posted_at": posted_at, "status": "posted", "channel": "api"}
        self._post(txn, posting_rules.legs("capture", {"gross": gross, "fee": fee}), account, merchant_id, posted_at,
                   payer_ref=payer)
        if book:
            self.book("EntryPosted", {"txn_ref": txn["txn_ref"], "txn_type": "capture", "merchant_id": merchant_id,
                                      "account_id": account, "client_ref": txn["client_ref"], "amount": gross, "fee": fee,
                                      "payer_ref": payer, "posted_at": posted_at})
        return txn

    def payout_of(self, account: str, merchant_id: str, amount: int, posted_at: str, *, book: bool = True) -> dict:
        txn = {"txn_ref": self.ref("pay"), "txn_type": "payout", "merchant_id": merchant_id, "account_id": account,
               "client_ref": f"payout-{posted_at[:10]}-{account}", "amount": amount, "posted_at": posted_at,
               "status": "posted", "rail": "bank", "run_id": f"weekly-{posted_at[:10]}"}
        self._post(txn, posting_rules.legs("payout", {"amount": amount}), account, merchant_id, posted_at)
        if book:
            self.book("PayoutSent", {"txn_ref": txn["txn_ref"], "merchant_id": merchant_id, "account_id": account,
                                     "amount": amount, "rail": "bank", "run_id": txn["run_id"], "posted_at": posted_at})
        return txn

    def settle(self, merchant_id: str, through: str, posted_at: str, *, book: bool = True,
               nets: dict[str, int] | None = None) -> dict | None:
        """Settle a merchant as ll-settlement-compute and -post do (or with the `nets` given, per account)."""
        compute = _load("settlement_compute_under_test", REPO / "services" / "settlement_compute" / "handler.py")
        merchant = self.dynamodb.row(settings.MERCHANTS_TABLE, merchant_id)
        currency = terms.currency_of(merchant_id)
        found = nets if nets is not None else {account["account_id"]: compute.net_of(account["account_id"], through)
                                               for account in merchant["accounts"]}
        found = {account: net for account, net in found.items() if net > 0}
        if not found:
            return None
        txn_ref = self.ref("set")
        client_ref = f"settle-{through}"
        summary = [{"currency": currency, "net": sum(found.values())}]
        txn = {"txn_ref": txn_ref, "txn_type": "settlement", "merchant_id": merchant_id, "account_id": merchant_id,
               "client_ref": client_ref, "through": through, "nets": summary, "posted_at": posted_at, "status": "posted"}
        for account, net in sorted(found.items()):
            self._post(dict(txn), posting_rules.legs("settlement", {"net": net}), account, merchant_id, posted_at)
        self.dynamodb.put(settings.TRANSACTIONS_TABLE, txn)
        if book:
            with mock.patch.object(timeutil, "now_iso", return_value=posted_at):
                self.book("SettlementCompleted", {"settlement_ref": txn_ref, "merchant_id": merchant_id, "through": through,
                                                  "nets": summary})
        return txn

    def adjust(self, account: str, merchant_id: str, txn_type: str, amount: int, posted_at: str) -> dict:
        """A transaction of a type the posting rules do not know, written as a hand-made posting would be."""
        txn = {"txn_ref": self.ref("adh"), "txn_type": txn_type, "merchant_id": merchant_id, "account_id": account,
               "amount": amount, "posted_at": posted_at, "status": "posted"}
        legs = [{"role": "platform_fees", "side": "debit", "amount": amount},
                {"role": "merchant_pending", "side": "credit", "amount": amount}]
        self._post(txn, legs, account, merchant_id, posted_at)
        return txn

    def book(self, detail_type: str, detail: dict) -> int:
        """What ll-gl-export books for the event."""
        return gl_export().record(detail_type, detail)

    # --- reading ---------------------------------------------------------------------------------
    def gl_lines(self, day: str) -> list[dict]:
        return sorted((row for row in self.dynamodb.rows(settings.GL_JOURNAL_TABLE) if row["day"] == day),
                      key=lambda row: row["line_id"])

    def report_keys(self) -> list[str]:
        return sorted(key for bucket, key in self.s3.objects if bucket == settings.FINANCE_EXPORTS_BUCKET)

    def report_json(self, key: str) -> dict:
        return json.loads(self.s3.text(settings.FINANCE_EXPORTS_BUCKET, key))


def dev_day(world: FinanceWorld, day: str = "2027-04-13") -> dict:
    """A development day: two merchants, captures on three accounts, last night's settlement of the
    day before, a payout of what was payable."""
    before = journal.previous_day(day)
    world.merchant("mer-devshop", accounts=["devshop-main"])
    world.merchant("mer-devmarket", accounts=["devmarket-main", "devmarket-eu"], fee_bps=90, fee_min=25)
    made = {"captures": []}
    for number, (account, merchant, gross) in enumerate((
            ("devshop-main", "mer-devshop", 1250), ("devshop-main", "mer-devshop", 4999),
            ("devmarket-main", "mer-devmarket", 20000), ("devmarket-eu", "mer-devmarket", 725))):
        made["captures"].append(world.capture(account, merchant, gross, f"{before}T1{number}:00:00Z"))
    made["settlements"] = [world.settle(merchant, before, f"{day}T00:15:0{n}Z")
                           for n, merchant in enumerate(("mer-devmarket", "mer-devshop"))]
    for number, (account, merchant, gross) in enumerate((
            ("devshop-main", "mer-devshop", 8800), ("devmarket-main", "mer-devmarket", 15075),
            ("devmarket-main", "mer-devmarket", 999))):
        made["captures"].append(world.capture(account, merchant, gross, f"{day}T0{number + 2}:30:00Z"))
    made["payouts"] = [world.payout_of("devshop-main", "mer-devshop", 6000, f"{day}T06:05:00Z")]
    return made
