"""In-memory stand-ins for the AWS clients the console uses, for tests that run without an account.

They implement the calls and the expression forms the console's code makes, and refuse anything
else loudly, so that a change to the code that relies on more than this is noticed here rather
than passing by accident.

    FakeDynamo   get_item, put_item, query, scan, transact_write_items (Put and Update)
    FakeS3       put_object, head_object, get_object, list_objects_v2 (paginator)
    FakeKMS      describe_key
"""

from __future__ import annotations

import copy
import datetime
import io
import re
from urllib.parse import parse_qsl

from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

_plain = TypeDeserializer().deserialize

TABLES = {
    "tenants": {"key": ("tenant_id",), "indexes": {}},
    "assets": {"key": ("tenant_id", "asset_id"), "indexes": {"by-asset": ("asset_id",)}},
    "audit": {"key": ("subject", "entry"), "indexes": {"by-operator": ("operator", "entry")}},
}


def error(code: str, message: str = "", **extra) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message or code}, **extra}, "Fake")


class Unsupported(AssertionError):
    """The code under test used a call or an expression the fake does not implement."""


# --- expressions -------------------------------------------------------------------------------

_PATH = r"[#A-Za-z_][#A-Za-z0-9_]*(?:\.[#A-Za-z_][#A-Za-z0-9_]*)*"


def _resolve(path: str, names: dict) -> list[str]:
    return [names.get(part, part) for part in path.split(".")]


def _lookup(item: dict, parts: list[str]):
    """The typed value at a path, or None."""
    value = item.get(parts[0])
    for part in parts[1:]:
        if value is None or "M" not in value:
            return None
        value = value["M"].get(part)
    return value


def _same(a: dict | None, b: dict | None) -> bool:
    if a is None or b is None:
        return False
    return _plain(a) == _plain(b)


def condition_holds(item: dict | None, expression: str | None, names: dict, values: dict) -> bool:
    if not expression:
        return True
    item = item or {}
    for clause in expression.split(" AND "):
        clause = clause.strip()
        match = re.fullmatch(rf"attribute_(not_)?exists\(({_PATH})\)", clause)
        if match:
            present = _lookup(item, _resolve(match.group(2), names)) is not None
            if present == bool(match.group(1)):
                return False
            continue
        match = re.fullmatch(rf"({_PATH}) (=|<) (:[A-Za-z0-9_]+)", clause)
        if not match:
            raise Unsupported(f"condition clause {clause!r}")
        current = _lookup(item, _resolve(match.group(1), names))
        wanted = values[match.group(3)]
        if match.group(2) == "=":
            if not _same(current, wanted):
                return False
        elif current is None or not _plain(current) < _plain(wanted):
            return False
    return True


def apply_update(item: dict, expression: str, names: dict, values: dict) -> dict:
    item = copy.deepcopy(item)
    match = re.fullmatch(r"(?:SET (?P<set>.+?))?\s*(?:REMOVE (?P<remove>.+))?", expression.strip())
    if not match or not (match.group("set") or match.group("remove")):
        raise Unsupported(f"update expression {expression!r}")
    for assignment in filter(None, (match.group("set") or "").split(", ")):
        target, _, value = assignment.partition(" = ")
        if not re.fullmatch(_PATH, target.strip()) or not value.strip().startswith(":"):
            raise Unsupported(f"assignment {assignment!r}")
        parts = _resolve(target.strip(), names)
        parent = item
        for part in parts[:-1]:
            if part not in parent or "M" not in parent[part]:
                raise error("ValidationException", "The document path provided in the update expression is invalid")
            parent = parent[part]["M"]
        parent[parts[-1]] = copy.deepcopy(values[value.strip()])
    for target in filter(None, (match.group("remove") or "").split(", ")):
        parts = _resolve(target.strip(), names)
        parent = item
        for part in parts[:-1]:
            parent = parent.get(part, {}).get("M", {})
        parent.pop(parts[-1], None)
    return item


# --- DynamoDB ----------------------------------------------------------------------------------

class FakeDynamo:
    def __init__(self):
        self.tables: dict[str, dict[tuple, dict]] = {name: {} for name in TABLES}
        self.calls: list[tuple[str, dict]] = []
        # Called with the TransactItems just before a transaction is evaluated (to race it).
        self.before_transaction = None

    def _key(self, table: str, item: dict) -> tuple:
        return tuple(_plain(item[name]) for name in TABLES[table]["key"])

    def items(self, table: str) -> list[dict]:
        return [{k: _plain(v) for k, v in item.items()} for item in self.tables[table].values()]

    def put_plain(self, table: str, record: dict) -> None:
        from boto3.dynamodb.types import TypeSerializer
        item = {k: TypeSerializer().serialize(v) for k, v in record.items()}
        self.tables[table][self._key(table, item)] = item

    def get_item(self, TableName, Key, ConsistentRead=False, ProjectionExpression=None):
        self.calls.append(("get_item", {"TableName": TableName, "Key": Key}))
        item = self.tables[TableName].get(self._key(TableName, Key))
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, TableName, Item, ConditionExpression=None, ExpressionAttributeNames=None,
                 ExpressionAttributeValues=None):
        self.calls.append(("put_item", {"TableName": TableName, "Item": Item}))
        key = self._key(TableName, Item)
        if not condition_holds(self.tables[TableName].get(key), ConditionExpression, ExpressionAttributeNames or {},
                               ExpressionAttributeValues or {}):
            raise error("ConditionalCheckFailedException")
        self.tables[TableName][key] = copy.deepcopy(Item)
        return {}

    def scan(self, TableName, ExclusiveStartKey=None, **unused):
        self.calls.append(("scan", {"TableName": TableName}))
        return {"Items": [copy.deepcopy(i) for i in self.tables[TableName].values()]}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ExpressionAttributeNames=None,
              IndexName=None, Limit=None, ScanIndexForward=True, ExclusiveStartKey=None, ProjectionExpression=None):
        self.calls.append(("query", {"TableName": TableName, "IndexName": IndexName}))
        names = ExpressionAttributeNames or {}
        schema = TABLES[TableName]["indexes"][IndexName] if IndexName else TABLES[TableName]["key"]
        found = [i for i in self.tables[TableName].values()
                 if condition_holds(i, KeyConditionExpression, names, ExpressionAttributeValues)]
        if len(schema) > 1:
            found.sort(key=lambda i: _plain(i[schema[1]]), reverse=not ScanIndexForward)
        if ExclusiveStartKey and len(schema) > 1:
            start = _plain(ExclusiveStartKey[schema[1]])
            found = [i for i in found if (_plain(i[schema[1]]) < start if not ScanIndexForward
                                          else _plain(i[schema[1]]) > start)]
        page = found[:Limit] if Limit else found
        answer = {"Items": [copy.deepcopy(i) for i in page]}
        if Limit and len(found) > Limit:
            answer["LastEvaluatedKey"] = {name: page[-1][name] for name in set(schema) | set(TABLES[TableName]["key"])}
        return answer

    def transact_write_items(self, TransactItems):
        self.calls.append(("transact_write_items", {"TransactItems": copy.deepcopy(TransactItems)}))
        if self.before_transaction:
            self.before_transaction(TransactItems)
        planned, reasons = [], []
        for entry in TransactItems:
            (kind, spec), = entry.items()
            table, names = spec["TableName"], spec.get("ExpressionAttributeNames") or {}
            values = spec.get("ExpressionAttributeValues") or {}
            key = self._key(table, spec["Item"] if kind == "Put" else spec["Key"])
            current = self.tables[table].get(key)
            if not condition_holds(current, spec.get("ConditionExpression"), names, values):
                reasons.append({"Code": "ConditionalCheckFailed"})
                continue
            reasons.append({"Code": "None"})
            if kind == "Put":
                planned.append((table, key, copy.deepcopy(spec["Item"])))
            elif kind == "Update":
                base = current or {name: spec["Key"][name] for name in TABLES[table]["key"]}
                planned.append((table, key, apply_update(base, spec["UpdateExpression"], names, values)))
            else:
                raise Unsupported(f"transaction item {kind}")
        if any(r["Code"] != "None" for r in reasons):
            raise error("TransactionCanceledException", "Transaction cancelled", CancellationReasons=reasons)
        for table, key, item in planned:
            self.tables[table][key] = item
        return {}


# --- S3 ----------------------------------------------------------------------------------------

class _Paginator:
    def __init__(self, s3):
        self.s3 = s3

    def paginate(self, Bucket, Prefix=""):
        self.s3.calls.append(("list_objects_v2", {"Bucket": Bucket, "Prefix": Prefix}))
        contents = [{"Key": key, "Size": len(obj["Body"]), "LastModified": obj["LastModified"]}
                    for (bucket, key), obj in sorted(self.s3.objects.items()) if bucket == Bucket and key.startswith(Prefix)]
        return [{"Contents": contents}] if contents else [{}]


class FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], dict] = {}
        self.calls: list[tuple[str, dict]] = []
        self._clock = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    def put_object(self, Bucket, Key, Body, ContentType="binary/octet-stream", Tagging=None, **encryption):
        self.calls.append(("put_object", {"Bucket": Bucket, "Key": Key, **encryption}))
        self._clock += datetime.timedelta(seconds=1)
        self.objects[(Bucket, Key)] = {"Body": bytes(Body), "ContentType": ContentType, "LastModified": self._clock,
                                       "Tags": dict(parse_qsl(Tagging or "")), "Encryption": encryption,
                                       "VersionId": f"v{len(self.calls)}"}
        return {"VersionId": self.objects[(Bucket, Key)]["VersionId"]}

    def _get(self, Bucket, Key) -> dict:
        found = self.objects.get((Bucket, Key))
        if found is None:
            raise error("404", "Not Found")
        return found

    def head_object(self, Bucket, Key):
        self.calls.append(("head_object", {"Bucket": Bucket, "Key": Key}))
        found = self._get(Bucket, Key)
        return {"ContentLength": len(found["Body"]), "ContentType": found["ContentType"],
                "LastModified": found["LastModified"]}

    def get_object(self, Bucket, Key, Range=None):
        self.calls.append(("get_object", {"Bucket": Bucket, "Key": Key}))
        found = self._get(Bucket, Key)
        return {"Body": io.BytesIO(found["Body"]), "ContentType": found["ContentType"],
                "LastModified": found["LastModified"], "VersionId": found["VersionId"]}

    def get_paginator(self, name):
        if name != "list_objects_v2":
            raise Unsupported(f"paginator {name}")
        return _Paginator(self)

    def buckets_touched(self) -> set[str]:
        return {call[1]["Bucket"] for call in self.calls}


# --- KMS ---------------------------------------------------------------------------------------

class FakeKMS:
    def __init__(self, keys: dict[str, dict] | None = None):
        self.keys = dict(keys or {})

    def add(self, alias: str, key_id: str, state: str = "Enabled", usage: str = "ENCRYPT_DECRYPT",
            spec: str = "SYMMETRIC_DEFAULT") -> None:
        self.keys[alias] = {"KeyId": key_id, "KeyState": state, "Enabled": state == "Enabled", "KeyUsage": usage,
                            "KeySpec": spec}

    def describe_key(self, KeyId):
        if KeyId not in self.keys:
            raise error("NotFoundException", f"Alias {KeyId} is not found.")
        return {"KeyMetadata": dict(self.keys[KeyId])}
