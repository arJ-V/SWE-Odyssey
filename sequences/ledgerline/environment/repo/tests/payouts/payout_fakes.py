"""In-memory stand-ins for AWS, so the payout functions and plugins run in tests: DynamoDB (with the
condition and update expressions they use, paged scans and queries), S3, SQS, and Lambda (running
ll-payouts and ll-payout-returns in this process). World() installs them as common.aws's clients.
"""

from __future__ import annotations

import importlib.util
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
for _service in ("payouts", "payout_returns"):
    if str(REPO / "services" / _service) not in sys.path:
        sys.path.append(str(REPO / "services" / _service))

from common import aws, maintenance, settings, terms  # noqa: E402

KEYS = {
    settings.ENTRIES_TABLE: ("account_id", "seq"),
    settings.BALANCES_TABLE: ("account_id", None),
    settings.TRANSACTIONS_TABLE: ("txn_ref", None),
    settings.MERCHANTS_TABLE: ("merchant_id", None),
    settings.TERMS_TABLE: ("merchant_id", None),
    settings.HOLDS_TABLE: ("hold_id", None),
    settings.PAYOUT_RUNS_TABLE: ("run_id", None),
    "payout_returns": ("return_id", None),
    "payout_recon": ("ref", None),
}
INDEXES = {
    (settings.HOLDS_TABLE, settings.HOLDS_BY_MERCHANT): ("merchant_id", "placed_at"),
    (settings.TRANSACTIONS_TABLE, settings.TRANSACTIONS_BY_ACCOUNT): ("account_id", "posted_at"),
    ("payout_returns", "by_merchant"): ("merchant_id", "recorded_at"),
    ("payout_returns", "by_resend_ref"): ("resend_ref", None),
}

_ser, _de = TypeSerializer(), TypeDeserializer()


def plain(item: dict) -> dict:
    from common.ledger_write import from_item
    return from_item(item)


def error(code: str, message: str = "") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}}, "FakeOperation")


# --- expressions ---------------------------------------------------------------------------------------

_TOKEN = re.compile(r"\s*(\(|\)|<>|>=|<=|=|<|>|,|[#:]?[A-Za-z_][A-Za-z0-9_]*)")


def _tokens(text: str) -> list[str]:
    out, position = [], 0
    while position < len(text.rstrip()):
        match = _TOKEN.match(text, position)
        if not match:
            raise AssertionError(f"fake DynamoDB cannot read {text[position:]!r}")
        out.append(match.group(1))
        position = match.end()
    return out


class Condition:
    """A condition expression: OR, AND, parentheses, = <> >= <= < >, attribute_exists/not_exists."""

    def __init__(self, text: str, names: dict, values: dict):
        self.tokens, self.position = _tokens(text), 0
        self.names, self.values = names or {}, {k: _de.deserialize(v) for k, v in (values or {}).items()}

    def holds(self, row: dict | None) -> bool:
        self.position = 0
        result = self._or(row or {})
        if self.position != len(self.tokens):
            raise AssertionError(f"fake DynamoDB: trailing {self.tokens[self.position:]}")
        return result

    def _peek(self):
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def _take(self):
        token = self.tokens[self.position]
        self.position += 1
        return token

    def _or(self, row):
        result = self._and(row)
        while self._peek() == "OR":
            self._take()
            right = self._and(row)
            result = result or right
        return result

    def _and(self, row):
        result = self._atom(row)
        while self._peek() == "AND":
            self._take()
            right = self._atom(row)
            result = result and right
        return result

    def _operand(self, row):
        token = self._take()
        if token.startswith(":"):
            return self.values[token]
        return row.get(self.names.get(token, token))

    def _atom(self, row):
        token = self._peek()
        if token == "(":
            self._take()
            result = self._or(row)
            assert self._take() == ")"
            return result
        if token in ("attribute_exists", "attribute_not_exists"):
            self._take()
            assert self._take() == "("
            name = self._take()
            assert self._take() == ")"
            present = self.names.get(name, name) in row
            return present if token == "attribute_exists" else not present
        left = self._operand(row)
        operator = self._take()
        right = self._operand(row)
        if operator == "=":
            return left == right
        if operator == "<>":
            return left != right
        if left is None or right is None:
            return False
        return {">=": left >= right, "<=": left <= right, "<": left < right, ">": left > right}[operator]


def _split_top(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return parts


def _value(expression: str, row: dict, names: dict, values: dict):
    expression = expression.strip()
    match = re.fullmatch(r"if_not_exists\(([#\w]+),\s*(:\w+)\)", expression)
    if match:
        name = names.get(match.group(1), match.group(1))
        return row[name] if name in row else values[match.group(2)]
    match = re.fullmatch(r"list_append\((.+),\s*(:\w+)\)", expression)
    if match:
        return list(_value(match.group(1), row, names, values)) + list(values[match.group(2)])
    if expression.startswith(":"):
        return values[expression]
    return row.get(names.get(expression, expression))


def apply_update(row: dict, expression: str, names: dict, values: dict) -> dict:
    values = {k: _de.deserialize(v) for k, v in (values or {}).items()}
    names = names or {}
    if not expression.startswith("SET "):
        raise AssertionError(f"fake DynamoDB reads SET updates only: {expression!r}")
    updated = dict(row)
    for assignment in _split_top(expression[4:]):
        target, _, source = assignment.partition("=")
        updated[names.get(target.strip(), target.strip())] = _value(source, row, names, values)
    return updated


# --- services ---------------------------------------------------------------------------------------------

class FakeDynamoDB:
    """Tables of plain dicts. Scans and queries return PAGE items at a time so callers must page."""

    PAGE = 4

    def __init__(self):
        self.tables: dict[str, dict] = {name: {} for name in KEYS}

    def _key(self, table: str, row: dict) -> tuple:
        hash_key, range_key = KEYS[table]
        return (row[hash_key], row.get(range_key)) if range_key else (row[hash_key],)

    def put(self, table: str, row: dict) -> None:
        self.tables[table][self._key(table, row)] = json.loads(json.dumps(row))

    def rows(self, table: str) -> list[dict]:
        return [json.loads(json.dumps(row)) for row in self.tables[table].values()]

    def row(self, table: str, *key) -> dict | None:
        found = self.tables[table].get(tuple(key))
        return json.loads(json.dumps(found)) if found else None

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

    def _table_key(self, TableName, Key) -> tuple:
        hash_key, range_key = KEYS[TableName]
        values = plain(Key)
        return (values[hash_key], values[range_key]) if range_key else (values[hash_key],)

    def get_item(self, TableName, Key, ConsistentRead=False):
        row = self.tables[TableName].get(self._table_key(TableName, Key))
        return {"Item": {k: _ser.serialize(v) for k, v in row.items()}} if row else {}

    def put_item(self, TableName, Item, ConditionExpression=None, ExpressionAttributeNames=None,
                 ExpressionAttributeValues=None, **kwargs):
        row = plain(Item)
        existing = self.tables[TableName].get(self._key(TableName, row))
        if ConditionExpression and not Condition(ConditionExpression, ExpressionAttributeNames,
                                                 ExpressionAttributeValues).holds(existing):
            raise error("ConditionalCheckFailedException")
        self.put(TableName, row)
        return {}

    def update_item(self, TableName, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None, ReturnValues="NONE", **kwargs):
        key = self._table_key(TableName, Key)
        existing = self.tables[TableName].get(key)
        if ConditionExpression and not Condition(ConditionExpression, ExpressionAttributeNames,
                                                 ExpressionAttributeValues).holds(existing):
            raise error("ConditionalCheckFailedException")
        row = dict(existing or plain(Key))
        updated = apply_update(row, UpdateExpression, ExpressionAttributeNames, ExpressionAttributeValues)
        self.put(TableName, updated)
        return {"Attributes": {k: _ser.serialize(v) for k, v in updated.items()}} if ReturnValues == "ALL_NEW" else {}

    def scan(self, TableName, ExclusiveStartKey=None, FilterExpression=None, ExpressionAttributeNames=None,
             ExpressionAttributeValues=None, **kwargs):
        rows = sorted(self.tables[TableName].values(), key=lambda r: json.dumps(r, sort_keys=True))
        answer = self._page(rows, ExclusiveStartKey, [k for k in KEYS[TableName] if k])
        if FilterExpression:
            condition = Condition(FilterExpression, ExpressionAttributeNames, ExpressionAttributeValues)
            answer["Items"] = [item for item in answer["Items"] if condition.holds(plain(item))]
        return answer

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, IndexName=None,
              ExclusiveStartKey=None, ExpressionAttributeNames=None, **kwargs):
        hash_key, range_key = INDEXES[(TableName, IndexName)] if IndexName else KEYS[TableName]
        condition = Condition(KeyConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues)
        rows = [r for r in self.tables[TableName].values() if hash_key in r and condition.holds(r)]
        table_keys = [k for k in KEYS[TableName] if k]
        def order(r):
            value = r.get(range_key) if range_key else None
            return (value is not None, value if value is not None else 0, json.dumps([r.get(k) for k in table_keys]))
        rows = sorted(rows, key=order)
        return self._page(rows, ExclusiveStartKey, list(dict.fromkeys([hash_key] + ([range_key] if range_key else [])
                                                                       + table_keys)))


class FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = Body if isinstance(Body, bytes) else Body.encode()
        return {}

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise error("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None, **kwargs):
        keys = sorted(key for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start:start + 3]
        answer = {"Contents": [{"Key": key} for key in page]}
        if start + 3 < len(keys):
            answer["NextContinuationToken"] = str(start + 3)
        return answer

    def text(self, bucket: str, key: str) -> str:
        return self.objects[(bucket, key)].decode()


class FakeSQS:
    def __init__(self):
        self.sent: list[dict] = []

    def get_queue_url(self, QueueName):
        return {"QueueUrl": f"https://sqs.fake/{QueueName}"}

    def send_message(self, QueueUrl, MessageBody, **kwargs):
        self.sent.append(dict(json.loads(MessageBody), _queue=QueueUrl.rsplit("/", 1)[-1], _attributes=kwargs))
        return {"MessageId": f"m{len(self.sent)}"}


def _load(name: str, path: Path):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def payouts_handler():
    """services/payouts/handler.py (its siblings import as the Lambda package has them)."""
    return _load("payouts_handler_under_test", REPO / "services" / "payouts" / "handler.py")


def returns_handler():
    return _load("payout_returns_handler_under_test", REPO / "services" / "payout_returns" / "handler.py")


class FakeLambda:
    """Runs ll-payouts and ll-payout-returns in this process."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def invoke(self, FunctionName, Payload=b"{}", **kwargs):
        handlers = {"ll-payouts": payouts_handler, "ll-payout-returns": returns_handler}
        if FunctionName not in handlers:
            raise error("ResourceNotFoundException", FunctionName)
        event = json.loads(Payload)
        self.calls.append((FunctionName, event))
        try:
            answer, failed = handlers[FunctionName]().lambda_handler(event, None), None
        except Exception as exc:          # the function failed: Lambda reports it, it does not raise
            answer, failed = {"errorMessage": str(exc), "errorType": type(exc).__name__}, "Unhandled"
        out = {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(answer, default=str).encode())}
        if failed:
            out["FunctionError"] = failed
        return out


class World:
    """A fresh set of fakes, installed as common.aws's clients until uninstall()."""

    def __init__(self):
        self.dynamodb, self.s3, self.sqs, self.lambda_ = FakeDynamoDB(), FakeS3(), FakeSQS(), FakeLambda()
        self._saved = dict(aws._clients)
        aws._clients.clear()
        aws._clients.update({"dynamodb": self.dynamodb, "s3": self.s3, "sqs": self.sqs, "lambda": self.lambda_})
        settings._recent.clear()
        terms._cache.clear()
        maintenance._url.clear()
        self._seq: dict[str, int] = {}
        self._txn = 0

    def uninstall(self) -> None:
        aws._clients.clear()
        aws._clients.update(self._saved)
        settings._recent.clear()
        terms._cache.clear()
        maintenance._url.clear()
        for name in ("payouts_handler_under_test",):
            module = sys.modules.get(name)
            if module is not None:
                module._url.clear()

    # --- rows --------------------------------------------------------------------------------------------
    def merchant(self, merchant_id: str, *, accounts=("example-main",), status: str = "active", currency: str = "USD",
                 schedule: str | None = "weekly", rail: str | None = "bank", **terms_fields) -> dict:
        record = {"merchant_id": merchant_id, "name": merchant_id.replace("mer-", "").title(), "status": status,
                  "timezone": "UTC", "onboarded_at": "2027-01-04", "channel": "sales", "currency": currency,
                  "accounts": [{"account_id": a, "currency": currency, "opened_at": "2027-01-04"} for a in accounts]}
        self.dynamodb.put(settings.MERCHANTS_TABLE, record)
        row = dict(terms.defaults(), merchant_id=merchant_id, currency=currency, version=1)
        if schedule is not None:
            row["payout_schedule"] = schedule
        else:
            row.pop("payout_schedule", None)
        if rail is not None:
            row["payout_rail"] = rail
        row.update(terms_fields)
        self.dynamodb.put(settings.TERMS_TABLE, row)
        return record

    def balance(self, ledger_account: str, balance: int, **extra) -> None:
        current = self.dynamodb.row(settings.BALANCES_TABLE, ledger_account) or {"account_id": ledger_account, "next_seq": 1}
        current.update(balance=balance, **extra)
        self.dynamodb.put(settings.BALANCES_TABLE, current)

    def entry(self, ledger_account: str, txn_ref: str, txn_type: str, side: str, amount: int, posted_at: str,
              **extra) -> dict:
        seq = self._seq.get(ledger_account, 0) + 1
        self._seq[ledger_account] = seq
        row = {"account_id": ledger_account, "seq": seq, "entry_id": f"{txn_ref}:{seq}", "txn_ref": txn_ref,
               "txn_type": txn_type, "side": side, "amount": amount, "posted_at": posted_at}
        row.update(extra)
        self.dynamodb.put(settings.ENTRIES_TABLE, row)
        return row

    def payout(self, account_id: str, merchant_id: str, amount: int, *, posted_at: str, rail: str = "bank",
               run_id: str = "", txn_ref: str | None = None) -> str:
        """A posted payout as ll-poster writes it: the transaction and its two entries."""
        self._txn += 1
        txn_ref = txn_ref or f"pay_{self._txn:020d}"
        row = {"txn_ref": txn_ref, "txn_type": "payout", "merchant_id": merchant_id, "account_id": account_id,
               "client_ref": f"payout-{run_id or posted_at[:10]}-{account_id}", "amount": amount, "posted_at": posted_at,
               "status": "posted", "rail": rail}
        if run_id:
            row["run_id"] = run_id
        self.dynamodb.put(settings.TRANSACTIONS_TABLE, row)
        self.entry(f"{account_id}.payable", txn_ref, "payout", "debit", amount, posted_at)
        self.entry(f"{account_id}.paidout", txn_ref, "payout", "credit", amount, posted_at)
        return txn_ref

    def hold(self, hold_id: str, merchant_id: str, *, active: bool = True) -> None:
        self.dynamodb.put(settings.HOLDS_TABLE, {"hold_id": hold_id, "merchant_id": merchant_id, "placed_by": "finance-ops",
                                                 "placed_at": "2027-03-01T09:00:00Z", "active": active,
                                                 "reason": "Held by a test until the test lifts it."})

    def returned(self, return_id: str, merchant_id: str, account_id: str, amount: int, *, status: str = "ready",
                 payout_ref: str | None = None, rail: str = "bank", **extra) -> dict:
        row = {"return_id": return_id, "payout_ref": payout_ref or return_id, "merchant_id": merchant_id,
               "account_id": account_id, "rail": rail, "amount": amount, "currency": "USD", "kind": "return",
               "reason": "TM01", "meaning": "received after the cut-off", "action": "resend",
               "returned_on": "2027-04-14", "recorded_at": f"2027-04-14T10:00:{len(self.dynamodb.tables['payout_returns']):02d}Z",
               "file": "bank/returns/20270414-1.txt", "checks": [], "status": status, "history": []}
        row.update(extra)
        self.dynamodb.put("payout_returns", row)
        return row

    def maintenance_requests(self) -> list[dict]:
        return [m for m in self.sqs.sent if m.get("txn_type") == "maintenance"]

    def payout_requests(self) -> list[dict]:
        return [m for m in self.sqs.sent if m.get("txn_type") == "payout"]
