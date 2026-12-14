"""In-memory stand-ins for the AWS calls the search indexer and the edge cache make, for tests that
run without an account.

They implement the calls and expression forms that code uses and refuse anything else loudly, so a
change that relies on more than this is noticed here rather than passing by accident.

    FakeDynamo   get_item, put_item, delete_item, query (key conditions with
                 `=` and begins_with, an index, Limit, ExclusiveStartKey, ProjectionExpression,
                 Select=COUNT), scan, batch_get_item, batch_write_item, transact_write_items
                 (ConditionCheck and Put)
    FakeLambda   invoke, answered by a Python function standing in for the invoked one
    FakeS3       generate_presigned_url (what the delivery function needs)

Batch calls can be made to leave work unprocessed (`unprocess_next`), as DynamoDB does under load,
and any call can be made to fail (`fail_on`).
"""

from __future__ import annotations

import copy
import io
import json
import re

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

_plain = TypeDeserializer().deserialize
_typed = TypeSerializer().serialize

TABLES = {
    "assets": {"key": ("tenant_id", "asset_id"), "indexes": {"by-asset": ("asset_id",)}},
    "tenants": {"key": ("tenant_id",), "indexes": {}},
    "search_index": {"key": ("tenant_id", "entry"), "indexes": {}},
    "edge_cache": {"key": ("scope", "entry"), "indexes": {"by-kind": ("kind", "entry")}},
}


def error(code: str, message: str = "", **extra) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}, **extra}, "Fake")


class Unsupported(AssertionError):
    """The code under test used a call or an expression the fake does not implement."""


def _value(item: dict | None, name: str):
    if not item or name not in item:
        return None
    return _plain(item[name])


def _clause(item: dict | None, clause: str, names: dict, values: dict) -> bool:
    clause = clause.strip()
    match = re.fullmatch(r"attribute_(not_)?exists\((#?\w+)\)", clause)
    if match:
        present = _value(item, names.get(match.group(2), match.group(2))) is not None
        return present != bool(match.group(1))
    match = re.fullmatch(r"begins_with\((#?\w+), (:\w+)\)", clause)
    if match:
        current = _value(item, names.get(match.group(1), match.group(1)))
        return isinstance(current, str) and current.startswith(_plain(values[match.group(2)]))
    match = re.fullmatch(r"(#?\w+) (=|<) (:\w+)", clause)
    if not match:
        raise Unsupported(f"condition clause {clause!r}")
    current = _value(item, names.get(match.group(1), match.group(1)))
    wanted = _plain(values[match.group(3)])
    if current is None:
        return False
    return current == wanted if match.group(2) == "=" else current < wanted


def holds(item: dict | None, expression: str | None, names: dict | None, values: dict | None) -> bool:
    """A condition of clauses joined by AND, or two joined by OR."""
    if not expression:
        return True
    names, values = names or {}, values or {}
    if " OR " in expression:
        if " AND " in expression:
            raise Unsupported(f"mixed AND/OR condition {expression!r}")
        return any(_clause(item, part, names, values) for part in expression.split(" OR "))
    return all(_clause(item, part, names, values) for part in expression.split(" AND "))


class FakeDynamo:
    def __init__(self):
        self.tables: dict[str, dict[tuple, dict]] = {name: {} for name in TABLES}
        self.calls: list[tuple[str, str]] = []
        self.fail_on: dict[str, Exception] = {}
        self.unprocess_next = 0          # items the next batch call leaves unprocessed
        self.before_transaction = None   # called with TransactItems before they are evaluated

    # helpers for tests
    def _record(self, call: str, table: str) -> None:
        self.calls.append((call, table))
        failure = self.fail_on.get(call) or self.fail_on.get(f"{call}:{table}")
        if failure is not None:
            raise failure

    def _key(self, table: str, item: dict) -> tuple:
        return tuple(_plain(item[name]) for name in TABLES[table]["key"])

    def put_plain(self, table: str, record: dict) -> None:
        item = {k: _typed(v) for k, v in record.items() if v is not None}
        self.tables[table][self._key(table, item)] = item

    def plain(self, table: str) -> list[dict]:
        return [{k: _plain(v) for k, v in item.items()} for item in self.tables[table].values()]

    def remove_plain(self, table: str, *key) -> None:
        self.tables[table].pop(tuple(key), None)

    # DynamoDB
    def get_item(self, TableName, Key, ConsistentRead=False, ProjectionExpression=None, ExpressionAttributeNames=None):
        self._record("get_item", TableName)
        item = self.tables[TableName].get(self._key(TableName, Key))
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, TableName, Item, ConditionExpression=None, ExpressionAttributeNames=None,
                 ExpressionAttributeValues=None):
        self._record("put_item", TableName)
        key = self._key(TableName, Item)
        if not holds(self.tables[TableName].get(key), ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
            raise error("ConditionalCheckFailedException")
        self.tables[TableName][key] = copy.deepcopy(Item)
        return {}

    def delete_item(self, TableName, Key, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None):
        self._record("delete_item", TableName)
        key = self._key(TableName, Key)
        if not holds(self.tables[TableName].get(key), ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
            raise error("ConditionalCheckFailedException")
        self.tables[TableName].pop(key, None)
        return {}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ExpressionAttributeNames=None,
              IndexName=None, Limit=None, ExclusiveStartKey=None, ProjectionExpression=None, Select=None,
              ConsistentRead=False, ScanIndexForward=True):
        self._record("query", TableName)
        names = ExpressionAttributeNames or {}
        schema = TABLES[TableName]["indexes"][IndexName] if IndexName else TABLES[TableName]["key"]
        rows = [i for i in self.tables[TableName].values()
                if all(name in i for name in schema)
                and holds(i, KeyConditionExpression, names, ExpressionAttributeValues)]
        order = list(schema) + [n for n in TABLES[TableName]["key"] if n not in schema]
        if not ScanIndexForward:
            raise Unsupported("backward queries")
        position = lambda i: tuple(_plain(i[n]) for n in order)  # noqa: E731
        rows.sort(key=position)
        if ExclusiveStartKey:
            start = tuple(_plain(ExclusiveStartKey[n]) for n in order)
            rows = [i for i in rows if position(i) > start]
        page = rows[:Limit] if Limit else rows
        answer: dict = {}
        if Limit and len(rows) > Limit:
            answer["LastEvaluatedKey"] = {n: copy.deepcopy(page[-1][n]) for n in order}
        if Select == "COUNT":
            answer["Count"] = len(page)
            return answer
        if ProjectionExpression:
            wanted = [names.get(p.strip(), p.strip()) for p in ProjectionExpression.split(",")]
            page = [{k: v for k, v in i.items() if k in wanted} for i in page]
        answer["Items"] = [copy.deepcopy(i) for i in page]
        answer["Count"] = len(page)
        return answer

    def scan(self, TableName, ExclusiveStartKey=None, **unused):
        self._record("scan", TableName)
        return {"Items": [copy.deepcopy(i) for i in self.tables[TableName].values()]}

    def batch_get_item(self, RequestItems):
        (table, request), = RequestItems.items()
        self._record("batch_get_item", table)
        if len(request["Keys"]) > 100:
            raise error("ValidationException", "Too many items requested for the BatchGetItem call")
        keys = list(request["Keys"])
        held_back = keys[len(keys) - min(self.unprocess_next, len(keys)):] if self.unprocess_next else []
        self.unprocess_next = 0
        found = [copy.deepcopy(self.tables[table][self._key(table, k)]) for k in keys
                 if k not in held_back and self._key(table, k) in self.tables[table]]
        answer = {"Responses": {table: found}}
        if held_back:
            answer["UnprocessedKeys"] = {table: {"Keys": held_back, "ConsistentRead": request.get("ConsistentRead", False)}}
        return answer

    def batch_write_item(self, RequestItems):
        (table, requests), = RequestItems.items()
        self._record("batch_write_item", table)
        if len(requests) > 25:
            raise error("ValidationException", "Too many items requested for the BatchWriteItem call")
        held_back = requests[len(requests) - min(self.unprocess_next, len(requests)):] if self.unprocess_next else []
        self.unprocess_next = 0
        for request in requests:
            if any(request is r for r in held_back):
                continue
            if "PutRequest" in request:
                item = request["PutRequest"]["Item"]
                self.tables[table][self._key(table, item)] = copy.deepcopy(item)
            elif "DeleteRequest" in request:
                self.tables[table].pop(self._key(table, request["DeleteRequest"]["Key"]), None)
            else:
                raise Unsupported(f"batch request {request!r}")
        return {"UnprocessedItems": {table: held_back}} if held_back else {"UnprocessedItems": {}}

    def transact_write_items(self, TransactItems):
        self._record("transact_write_items", "*")
        if self.before_transaction:
            self.before_transaction(TransactItems)
        reasons, planned = [], []
        for entry in TransactItems:
            (kind, spec), = entry.items()
            table = spec["TableName"]
            if kind == "ConditionCheck":
                current = self.tables[table].get(self._key(table, spec["Key"]))
                ok = holds(current, spec["ConditionExpression"], spec.get("ExpressionAttributeNames"),
                           spec.get("ExpressionAttributeValues"))
            elif kind == "Put":
                current = self.tables[table].get(self._key(table, spec["Item"]))
                ok = holds(current, spec.get("ConditionExpression"), spec.get("ExpressionAttributeNames"),
                           spec.get("ExpressionAttributeValues"))
                planned.append((table, self._key(table, spec["Item"]), copy.deepcopy(spec["Item"])))
            else:
                raise Unsupported(f"transaction item {kind}")
            reasons.append({"Code": "None" if ok else "ConditionalCheckFailed"})
        if any(r["Code"] != "None" for r in reasons):
            raise error("TransactionCanceledException", "Transaction cancelled", CancellationReasons=reasons)
        for table, key, item in planned:
            self.tables[table][key] = item
        return {}


class FakeLambda:
    """`invoke` answered by functions[name](event) -> the function's return value. A function that
    raises is answered as Lambda answers a function error."""

    def __init__(self, functions: dict | None = None):
        self.functions = dict(functions or {})
        self.invocations: list[tuple[str, dict]] = []

    def invoke(self, FunctionName, Payload, InvocationType="RequestResponse"):
        event = json.loads(Payload)
        self.invocations.append((FunctionName, event))
        if FunctionName not in self.functions:
            raise error("ResourceNotFoundException", f"Function not found: {FunctionName}")
        try:
            result = self.functions[FunctionName](event)
        except Exception as exc:  # noqa: BLE001 - as Lambda reports an unhandled error
            body = json.dumps({"errorMessage": str(exc), "errorType": type(exc).__name__}).encode()
            return {"StatusCode": 200, "FunctionError": "Unhandled", "Payload": io.BytesIO(body)}
        return {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(result).encode())}


class FakeS3:
    def __init__(self):
        self.signed: list[dict] = []

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        self.signed.append(dict(Params, ExpiresIn=ExpiresIn))
        return (f"https://storage.invalid/{Params['Bucket']}/{len(self.signed)}"
                f"?ct={Params.get('ResponseContentType', '')}&expires={ExpiresIn}")
