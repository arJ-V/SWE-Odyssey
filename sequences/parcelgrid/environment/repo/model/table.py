"""Access to the `parcelgrid` table. The only module that calls DynamoDB's write operations.

Entities (model/entities.py) build keys and attributes; this module turns them into requests.
Items are plain Python values on both sides: numbers come back as int or float.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from common import aws, names
from model.errors import ConditionFailed, TransientStoreError

_serializer, _deserializer = TypeSerializer(), TypeDeserializer()
_TRANSIENT = {"ProvisionedThroughputExceededException", "ThrottlingException", "RequestLimitExceeded",
              "InternalServerError", "ServiceUnavailable"}


def _ddb():
    return aws.client("dynamodb")


def to_wire(item: dict) -> dict:
    def clean(value):
        if isinstance(value, float):
            return Decimal(str(value))
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value
    return {name: _serializer.serialize(clean(value)) for name, value in item.items()}


def from_wire(item: dict | None) -> dict | None:
    """A DynamoDB-JSON item (a response, or an image in a stream record) as plain values."""
    if item is None:
        return None

    def plain(value):
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, list):
            return [plain(v) for v in value]
        if isinstance(value, set):
            return sorted(plain(v) for v in value)
        return value
    return {name: plain(_deserializer.deserialize(value)) for name, value in item.items()}


def _call(operation: str, **request):
    try:
        return getattr(_ddb(), operation)(TableName=names.TABLE, **request)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code == "ConditionalCheckFailedException":
            raise ConditionFailed(f"{operation}: condition not met") from None
        if code in _TRANSIENT:
            raise TransientStoreError(f"{operation}: {code}") from exc
        raise


def _expression(request: dict, values: dict | None, attribute_names: dict | None) -> dict:
    if values:
        request["ExpressionAttributeValues"] = to_wire(values)
    if attribute_names:
        request["ExpressionAttributeNames"] = attribute_names
    return request


def key(pk: str, sk: str) -> dict:
    return {"PK": {"S": pk}, "SK": {"S": sk}}


def get(pk: str, sk: str, *, consistent: bool = True) -> dict | None:
    return from_wire(_call("get_item", Key=key(pk, sk), ConsistentRead=consistent).get("Item"))


def put(item: dict, *, condition: str | None = None, values: dict | None = None, attribute_names: dict | None = None) -> None:
    request: dict = {"Item": to_wire(item)}
    if condition:
        request["ConditionExpression"] = condition
    _call("put_item", **_expression(request, values, attribute_names))


def update(pk: str, sk: str, expression: str, *, values: dict | None = None, attribute_names: dict | None = None,
           condition: str | None = None) -> dict:
    """Apply an update expression and return the item as it is afterwards."""
    request: dict = {"Key": key(pk, sk), "UpdateExpression": expression, "ReturnValues": "ALL_NEW"}
    if condition:
        request["ConditionExpression"] = condition
    return from_wire(_call("update_item", **_expression(request, values, attribute_names)).get("Attributes"))


def delete(pk: str, sk: str, *, condition: str | None = None, values: dict | None = None,
           attribute_names: dict | None = None) -> None:
    request: dict = {"Key": key(pk, sk)}
    if condition:
        request["ConditionExpression"] = condition
    _call("delete_item", **_expression(request, values, attribute_names))


def _batch(requests: list[dict]) -> int:
    pending, written = requests, 0
    while pending:
        try:
            response = _ddb().batch_write_item(RequestItems={names.TABLE: pending})
        except ClientError as exc:
            raise TransientStoreError(f"batch_write_item: {exc.response.get('Error', {}).get('Code')}") from exc
        left = response.get("UnprocessedItems", {}).get(names.TABLE, [])
        written += len(pending) - len(left)
        pending = left
    return written


def batch_put(items: list[dict], *, workers: int = 8) -> int:
    """Put many items (no conditions): 25 per request, several requests at a time, resending
    whatever DynamoDB did not take."""
    requests = [{"PutRequest": {"Item": to_wire(item)}} for item in items]
    chunks = [requests[start:start + 25] for start in range(0, len(requests), 25)]
    if len(chunks) <= 1:
        return sum(_batch(chunk) for chunk in chunks)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return sum(pool.map(_batch, chunks))


def query(pk: str, *, sk_prefix: str | None = None, forward: bool = True, limit: int | None = None,
          start_key: dict | None = None, index: str | None = None, pk_name: str = "PK", sk_name: str = "SK",
          consistent: bool = False) -> tuple[list[dict], dict | None]:
    """One page of a partition. Returns (items, last evaluated key or None)."""
    request: dict = {"KeyConditionExpression": "#pk = :pk", "ExpressionAttributeNames": {"#pk": pk_name},
                     "ExpressionAttributeValues": {":pk": {"S": pk}}, "ScanIndexForward": forward}
    if sk_prefix is not None:
        request["KeyConditionExpression"] += " AND begins_with(#sk, :sk)"
        request["ExpressionAttributeNames"]["#sk"] = sk_name
        request["ExpressionAttributeValues"][":sk"] = {"S": sk_prefix}
    if limit:
        request["Limit"] = limit
    if start_key:
        request["ExclusiveStartKey"] = start_key
    if index:
        request["IndexName"] = index
    elif consistent:
        request["ConsistentRead"] = True
    page = _call("query", **request)
    return [from_wire(item) for item in page.get("Items", [])], page.get("LastEvaluatedKey")


def query_all(pk: str, **options) -> list[dict]:
    """Every item of a partition, following the pages."""
    items: list[dict] = []
    start_key = None
    while True:
        page, start_key = query(pk, start_key=start_key, **options)
        items += page
        if not start_key:
            return items


def scan_pages(*, sk_equals: str | None = None, sk_prefix: str | None = None, page_size: int | None = None):
    """Yield the table page by page (a page is at most 1 MB of items before the filter is applied).

    sk_equals / sk_prefix keep only one entity's items. Reads are strongly consistent.
    """
    request: dict = {"ConsistentRead": True}
    if sk_equals is not None:
        request.update(FilterExpression="SK = :sk", ExpressionAttributeValues={":sk": {"S": sk_equals}})
    elif sk_prefix is not None:
        request.update(FilterExpression="begins_with(SK, :sk)", ExpressionAttributeValues={":sk": {"S": sk_prefix}})
    if page_size:
        request["Limit"] = page_size
    while True:
        page = _call("scan", **request)
        yield [from_wire(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]
