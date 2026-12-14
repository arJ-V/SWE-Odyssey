"""An in-memory catalog for the portal's tests: the DynamoDB calls mv-portal makes, and no others.

    get_item         with or without ProjectionExpression
    query            KeyConditionExpression on the partition key, ProjectionExpression,
                     FilterExpression of comparisons joined by AND, paged (PAGE items a page)
    batch_get_item   with ProjectionExpression; can leave keys unprocessed on purpose

Any other call, or an expression form the code under test did not use when these were written,
raises Unsupported, so that a change to what the portal asks of the catalog shows up here as a
failing test rather than as a fake that quietly answers something else. Pages are deliberately
small so that every listing test also exercises paging through the partition.

The portal only reads. The fake has no write calls at all: a test that seeds data uses put_plain,
which is not a DynamoDB call, and a portal change that writes fails with AttributeError.
"""

from __future__ import annotations

import copy
import re

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

_plain = TypeDeserializer().deserialize
_typed = TypeSerializer().serialize

PAGE = 5

KEYS = {"assets": ("tenant_id", "asset_id"), "tenants": ("tenant_id",)}


class Unsupported(AssertionError):
    """The code under test used a call or an expression the fake does not implement."""


def _names(expression: str, names: dict | None) -> list[str]:
    out = []
    for part in expression.split(","):
        part = part.strip()
        if not re.fullmatch(r"#?[A-Za-z_][A-Za-z0-9_]*", part):
            raise Unsupported(f"projection part {part!r} (top-level attributes only)")
        out.append((names or {}).get(part, part))
    return out


def _resolved(projection: str | None, names: dict | None) -> list[str] | None:
    return sorted(_names(projection, names)) if projection else None


def _project(item: dict, projection: str | None, names: dict | None) -> dict:
    if not projection:
        return copy.deepcopy(item)
    wanted = _names(projection, names)
    return {name: copy.deepcopy(value) for name, value in item.items() if name in wanted}


_COMPARISON = re.compile(r"^(#?[A-Za-z_][A-Za-z0-9_]*) (=|<>|<|<=|>|>=) (:[A-Za-z0-9_]+)$")


def _holds(item: dict, expression: str | None, names: dict | None, values: dict | None) -> bool:
    if not expression:
        return True
    for clause in expression.split(" AND "):
        match = _COMPARISON.match(clause.strip())
        if not match:
            raise Unsupported(f"filter clause {clause!r}")
        name = (names or {}).get(match.group(1), match.group(1))
        if name not in item:
            return False
        mine, theirs = _plain(item[name]), _plain((values or {})[match.group(3)])
        if type(mine) is not type(theirs) and not all(hasattr(x, "as_integer_ratio") for x in (mine, theirs)):
            return False
        holds = {"=": mine == theirs, "<>": mine != theirs, "<": mine < theirs, "<=": mine <= theirs,
                 ">": mine > theirs, ">=": mine >= theirs}[match.group(2)]
        if not holds:
            return False
    return True


class FakeDynamo:
    def __init__(self):
        self.tables: dict[str, dict[tuple, dict]] = {name: {} for name in KEYS}
        self.calls: list[tuple[str, dict]] = []
        self.unprocessed_rounds = 0          # batch_get_item leaves keys unprocessed this many times

    # --- seeding (not a DynamoDB call) ---------------------------------------------------------

    def put_plain(self, table: str, record: dict) -> None:
        item = {name: _typed(value) for name, value in record.items() if value is not None}
        self.tables[table][tuple(record[k] for k in KEYS[table])] = item

    def delete_plain(self, table: str, *key) -> None:
        self.tables[table].pop(tuple(key), None)

    def _key_of(self, table: str, key: dict) -> tuple:
        if table not in KEYS:
            raise Unsupported(f"table {table}")
        if set(key) != set(KEYS[table]):
            raise Unsupported(f"key {sorted(key)} of {table}")
        return tuple(_plain(key[k]) for k in KEYS[table])

    # --- calls ---------------------------------------------------------------------------------

    def get_item(self, TableName, Key, ConsistentRead=False, ProjectionExpression=None, ExpressionAttributeNames=None):
        self.calls.append(("get_item", {"TableName": TableName, "projected": _resolved(ProjectionExpression, ExpressionAttributeNames)}))
        item = self.tables[TableName].get(self._key_of(TableName, Key))
        return {"Item": _project(item, ProjectionExpression, ExpressionAttributeNames)} if item else {}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ExpressionAttributeNames=None,
              ProjectionExpression=None, FilterExpression=None, ExclusiveStartKey=None, IndexName=None,
              Limit=None, ScanIndexForward=True, ConsistentRead=False):
        self.calls.append(("query", {"TableName": TableName, "FilterExpression": FilterExpression,
                                     "projected": _resolved(ProjectionExpression, ExpressionAttributeNames)}))
        if IndexName is not None or Limit is not None or not ScanIndexForward:
            raise Unsupported("query with an index, a limit or a backward scan")
        match = re.fullmatch(r"(#?[A-Za-z_]+) = (:[A-Za-z0-9_]+)", KeyConditionExpression.strip())
        if not match:
            raise Unsupported(f"key condition {KeyConditionExpression!r}")
        partition = (ExpressionAttributeNames or {}).get(match.group(1), match.group(1))
        if partition != KEYS[TableName][0]:
            raise Unsupported(f"key condition on {partition}")
        wanted = _plain(ExpressionAttributeValues[match.group(2)])
        rows = sorted((key, item) for key, item in self.tables[TableName].items() if key[0] == wanted)
        if ExclusiveStartKey is not None:
            start = self._key_of(TableName, ExclusiveStartKey)
            rows = [(key, item) for key, item in rows if key > start]
        page, rest = rows[:PAGE], rows[PAGE:]
        answer = {"Items": [_project(item, ProjectionExpression, ExpressionAttributeNames) for _, item in page
                            if _holds(item, FilterExpression, ExpressionAttributeNames, ExpressionAttributeValues)]}
        answer["Count"] = len(answer["Items"])
        if rest:
            last = page[-1][1]
            answer["LastEvaluatedKey"] = {k: last[k] for k in KEYS[TableName]}
        return answer

    def batch_get_item(self, RequestItems):
        self.calls.append(("batch_get_item", {"tables": sorted(RequestItems)}))
        responses: dict[str, list] = {}
        unprocessed: dict[str, dict] = {}
        for table, request in RequestItems.items():
            if len(request["Keys"]) > 100:
                raise Unsupported("more than 100 keys in one batch")
            keys = list(request["Keys"])
            if self.unprocessed_rounds > 0 and len(keys) > 1:
                self.unprocessed_rounds -= 1
                half = len(keys) // 2
                keys, left = keys[:half], keys[half:]
                unprocessed[table] = dict(request, Keys=left)
            for key in keys:
                item = self.tables[table].get(self._key_of(table, key))
                if item:
                    responses.setdefault(table, []).append(
                        _project(item, request.get("ProjectionExpression"), request.get("ExpressionAttributeNames")))
        return {"Responses": responses, "UnprocessedKeys": unprocessed}

    def projections(self, table: str = "assets") -> list[list[str] | None]:
        """The attributes every query and get of `table` asked for, in order (None: the whole item)."""
        return [arguments["projected"] for call, arguments in self.calls
                if call in ("query", "get_item") and arguments["TableName"] == table]
