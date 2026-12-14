"""In-memory stand-ins for the AWS services the console and its ledgerctl plugins use, so their
tests run without AWS: DynamoDB (the tables and indexes the console reads and writes, conditional
transactions, paged scans and queries), SSM parameters, and Lambda (which runs ll-console's
handler in this process).

    world = console_fakes.World()           # installs itself as common.aws's clients
    world.merchant("mer-example", accounts=["example-main"])
    handler = console_fakes.console_handler()
"""

from __future__ import annotations

import importlib
import io
import json
import re
import sys
from pathlib import Path

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import aws, settings, terms  # noqa: E402

CONSOLE_MODULES = ("handler", "audit", "jobs", "records", "lifecycle_api", "accounts_api", "kyc_api", "holds_api",
                   "merchants_api", "terms_api")
TEAMS = "finance-ops,risk,sales-ops,legal,onboarding,support"

# table -> (hash key, range key or None); index -> (table, hash key, range key or None)
KEYS = {
    settings.MERCHANTS_TABLE: ("merchant_id", None),
    settings.TERMS_TABLE: ("merchant_id", None),
    settings.HOLDS_TABLE: ("hold_id", None),
    settings.AUDIT_TABLE: ("audit_id", None),
    settings.BALANCES_TABLE: ("account_id", None),
    settings.TRANSACTIONS_TABLE: ("txn_ref", None),
}
INDEXES = {
    (settings.HOLDS_TABLE, settings.HOLDS_BY_MERCHANT): ("merchant_id", "placed_at"),
    (settings.AUDIT_TABLE, settings.AUDIT_BY_SUBJECT): ("subject", "at"),
    (settings.TRANSACTIONS_TABLE, settings.TRANSACTIONS_BY_ACCOUNT): ("account_id", "posted_at"),
}

_ser, _de = TypeSerializer(), TypeDeserializer()


def plain(item: dict) -> dict:
    from common.ledger_write import from_item
    return from_item(item)


def _error(code: str, message: str = "") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}}, "FakeOperation")


class FakeDynamoDB:
    """Tables of plain dicts. Scans and queries return PAGE items at a time so callers must page."""

    PAGE = 3

    def __init__(self):
        self.tables: dict[str, dict] = {name: {} for name in KEYS}
        self.transactions = 0

    # --- helpers ---------------------------------------------------------------------------------
    def _key(self, table: str, item: dict) -> tuple:
        hash_key, range_key = KEYS[table]
        return (item[hash_key], item.get(range_key)) if range_key else (item[hash_key],)

    def put(self, table: str, row: dict) -> None:
        self.tables[table][self._key(table, row)] = json.loads(json.dumps(row))

    def rows(self, table: str) -> list[dict]:
        return [json.loads(json.dumps(row)) for row in self.tables[table].values()]

    def _page(self, rows: list[dict], start, key_names: list[str]):
        if start:
            marker = tuple(plain(start).get(k) for k in key_names)
            position = next((n for n, row in enumerate(rows) if tuple(row.get(k) for k in key_names) == marker), -1)
            rows = rows[position + 1:]
        page = rows[:self.PAGE]
        answer = {"Items": [{k: _ser.serialize(v) for k, v in row.items()} for row in page]}
        if len(rows) > self.PAGE:
            last = page[-1]
            answer["LastEvaluatedKey"] = {k: _ser.serialize(last[k]) for k in key_names if last.get(k) is not None}
        return answer

    # --- the client's methods ---------------------------------------------------------------------
    def get_item(self, TableName, Key, ConsistentRead=False):
        key = tuple(_de.deserialize(Key[name]) for name in [k for k in KEYS[TableName] if k])
        row = self.tables[TableName].get(key)
        return {"Item": {k: _ser.serialize(v) for k, v in row.items()}} if row else {}

    def put_item(self, TableName, Item, **kwargs):
        self.put(TableName, plain(Item))
        return {}

    def scan(self, TableName, ExclusiveStartKey=None, **kwargs):
        rows = sorted(self.tables[TableName].values(), key=lambda r: json.dumps(r, sort_keys=True))
        return self._page(rows, ExclusiveStartKey, [k for k in KEYS[TableName] if k])

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, IndexName=None,
              ExclusiveStartKey=None, **kwargs):
        hash_key, range_key = INDEXES[(TableName, IndexName)] if IndexName else KEYS[TableName]
        values = {name: _de.deserialize(value) for name, value in ExpressionAttributeValues.items()}
        match = re.fullmatch(r"(\w+) = (:\w+)(?: AND (\w+) (BETWEEN (:\w+) AND (:\w+)|>= (:\w+)|<= (:\w+)))?",
                             KeyConditionExpression.strip())
        if not match or match.group(1) != hash_key:
            raise AssertionError(f"fake query does not read {KeyConditionExpression!r}")
        rows = [r for r in self.tables[TableName].values() if r.get(hash_key) == values[match.group(2)]]
        if match.group(3):
            field = match.group(3)
            if match.group(5):
                rows = [r for r in rows if values[match.group(5)] <= r.get(field, "") <= values[match.group(6)]]
            elif match.group(7):
                rows = [r for r in rows if r.get(field, "") >= values[match.group(7)]]
            else:
                rows = [r for r in rows if r.get(field, "") <= values[match.group(8)]]
        table_keys = [k for k in KEYS[TableName] if k]
        rows = sorted(rows, key=lambda r: (str(r.get(range_key, "")), json.dumps([r.get(k) for k in table_keys])))
        return self._page(rows, ExclusiveStartKey, list(dict.fromkeys([hash_key] + ([range_key] if range_key else [])
                                                                       + table_keys)))

    def _condition_holds(self, table: str, row: dict | None, put: dict) -> bool:
        expression = put.get("ConditionExpression")
        if not expression:
            return True
        values = {name: _de.deserialize(v) for name, v in (put.get("ExpressionAttributeValues") or {}).items()}
        names = put.get("ExpressionAttributeNames") or {}
        current = row or {}

        def attribute(name: str) -> str:
            return names.get(name, name)

        clauses = [c.strip() for c in expression.split(" AND ")]
        for clause in clauses:
            exists = re.fullmatch(r"attribute_(not_)?exists\(([#\w]+)\)", clause)
            equal = re.fullmatch(r"([#\w]+) = (:\w+)", clause)
            if exists:
                present = attribute(exists.group(2)) in current
                if present == bool(exists.group(1)):
                    return False
            elif equal:
                if current.get(attribute(equal.group(1))) != values[equal.group(2)]:
                    return False
            else:
                raise AssertionError(f"fake transaction does not read {clause!r}")
        return True

    def transact_write_items(self, TransactItems):
        staged = []
        for operation in TransactItems:
            put = operation["Put"]
            table, row = put["TableName"], plain(put["Item"])
            existing = self.tables[table].get(self._key(table, row))
            if not self._condition_holds(table, existing, put):
                raise _error("TransactionCanceledException", "ConditionalCheckFailed")
            staged.append((table, row))
        for table, row in staged:
            self.put(table, row)
        self.transactions += 1
        return {}


class FakeSSM:
    def __init__(self):
        self.parameters: dict[str, str] = {settings.OPERATORS_PARAMETER: TEAMS}

    def get_parameter(self, Name, WithDecryption=False):
        if Name not in self.parameters:
            raise _error("ParameterNotFound")
        return {"Parameter": {"Name": Name, "Value": self.parameters[Name]}}

    def put_parameter(self, Name, Value, Type="String", Overwrite=False):
        if Name in self.parameters and not Overwrite:
            raise _error("ParameterAlreadyExists")
        self.parameters[Name] = Value
        return {"Version": 1}


class FakeLambda:
    """Runs ll-console's handler in this process; other functions do not exist."""

    def __init__(self):
        self.calls: list[dict] = []

    def invoke(self, FunctionName, Payload=b"{}", **kwargs):
        if FunctionName != "ll-console":
            raise _error("ResourceNotFoundException", FunctionName)
        event = json.loads(Payload)
        self.calls.append(event)
        try:
            answer, error = console_handler().lambda_handler(event, None), None
        except Exception as exc:          # the function failed: Lambda reports it, it does not raise
            answer, error = {"errorMessage": str(exc), "errorType": type(exc).__name__}, "Unhandled"
        out = {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(answer).encode())}
        if error:
            out["FunctionError"] = error
        return out


def console_handler():
    """ll-console's handler module, imported from services/console as the Lambda package has it."""
    path = str(REPO / "services" / "console")
    if sys.path[0] != path:
        if path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)
        for name in CONSOLE_MODULES:
            sys.modules.pop(name, None)
    return importlib.import_module("handler")


class World:
    """A fresh set of fakes, installed as common.aws's clients until uninstall()."""

    def __init__(self):
        self.dynamodb, self.ssm, self.lambda_ = FakeDynamoDB(), FakeSSM(), FakeLambda()
        self._saved = dict(aws._clients)
        aws._clients.clear()
        aws._clients.update({"dynamodb": self.dynamodb, "ssm": self.ssm, "lambda": self.lambda_})
        settings._recent.clear()
        terms._cache.clear()

    def uninstall(self) -> None:
        aws._clients.clear()
        aws._clients.update(self._saved)
        settings._recent.clear()
        terms._cache.clear()

    # --- rows ----------------------------------------------------------------------------------------
    def merchant(self, merchant_id: str, *, accounts=("example-main",), channel: str = "sales", status: str = "active",
                 currency: str = "USD", timezone: str = "Europe/London", **extra) -> dict:
        record = {"merchant_id": merchant_id, "name": merchant_id.replace("mer-", "").title(), "status": status,
                  "timezone": timezone, "onboarded_at": "2027-06-02", "channel": channel, "currency": currency,
                  "accounts": [{"account_id": a, "currency": currency, "opened_at": "2027-06-02"} for a in accounts]}
        record.update(extra)
        self.dynamodb.put(settings.MERCHANTS_TABLE, record)
        return record

    def terms(self, merchant_id: str, **fields) -> dict:
        row = dict(terms.defaults(), merchant_id=merchant_id, version=1, updated_by="sales-ops",
                   updated_at="2027-06-02T11:20:00Z", contract={"msa": "MSA-EXAMPLE-1", "signed": "2027-06-02",
                                                                "clauses": {}})
        row.update(fields)
        self.dynamodb.put(settings.TERMS_TABLE, row)
        return row

    def hold(self, hold_id: str, merchant_id: str, *, placed_by: str = "finance-ops", placed_at: str = "2028-01-05T09:00:00Z",
             active: bool = True, reason: str = "A hold placed by a test; lift it when the test is done.", **extra) -> dict:
        row = {"hold_id": hold_id, "merchant_id": merchant_id, "placed_by": placed_by, "placed_at": placed_at,
               "reason": reason, "active": active, "updated_at": extra.pop("updated_at", placed_at),
               "updated_by": placed_by, "history": [{"at": placed_at, "by": placed_by, "action": "placed"}]}
        row.update(extra)
        self.dynamodb.put(settings.HOLDS_TABLE, row)
        return row

    def balance(self, ledger_account: str, balance: int) -> None:
        self.dynamodb.put(settings.BALANCES_TABLE, {"account_id": ledger_account, "balance": balance, "next_seq": 2})

    def audit(self, subject: str, action: str, at: str, actor: str = "sales-ops", **detail) -> None:
        self.dynamodb.put(settings.AUDIT_TABLE, {"audit_id": f"aud_{len(self.dynamodb.tables[settings.AUDIT_TABLE]):04d}",
                                                 "actor": actor, "subject": subject, "action": action, "at": at,
                                                 "detail": detail})

    def stored(self, table: str, key: str) -> dict | None:
        row = self.dynamodb.tables[table].get((key,))
        return json.loads(json.dumps(row)) if row else None

    def audit_of(self, subject: str) -> list[dict]:
        return sorted((r for r in self.dynamodb.rows(settings.AUDIT_TABLE) if r["subject"] == subject),
                      key=lambda r: r["at"])

    def api(self, method: str, path: str, body: dict | None = None, *, operator: str) -> tuple[int, dict]:
        """One AdminAPI request, as API Gateway hands it to ll-console (stands in for console_client.call)."""
        handler = console_handler()
        route, _, query = path.partition("?")
        parts = route.strip("/").split("/")
        for method_, resource in handler.ROUTES:
            template = resource.strip("/").split("/")
            if method_ != method or len(template) != len(parts):
                continue
            names = {t[1:-1]: p for t, p in zip(template, parts) if t.startswith("{")}
            if all(t == p for t, p in zip(template, parts) if not t.startswith("{")):
                event = {"httpMethod": method, "resource": resource, "pathParameters": names or None,
                         "queryStringParameters": dict(pair.split("=", 1) for pair in query.split("&") if pair) or None,
                         "headers": {"X-Operator": operator}, "body": json.dumps(body) if body is not None else None}
                answer = handler.lambda_handler(event, None)
                return answer["statusCode"], json.loads(answer["body"])
        return 404, {"error": "not_found"}

    def job(self, name: str, body: dict, operator: str) -> dict:
        """One console job through the fake Lambda, as bin/ledgerctl sends it."""
        answer = self.lambda_.invoke(FunctionName="ll-console", Payload=json.dumps(
            {"console_job": name, "operator": operator, "body": body}).encode())
        payload = json.loads(answer["Payload"].read())
        if answer.get("FunctionError"):
            raise AssertionError(f"ll-console failed: {payload}")
        return payload
