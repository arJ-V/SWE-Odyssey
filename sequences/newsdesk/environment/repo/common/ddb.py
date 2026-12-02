"""Plain Python values <-> DynamoDB attribute values."""

from decimal import Decimal

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, set):
        return sorted(_plain(v) for v in value)
    return value


def to_item(record):
    """A dict of plain values as a DynamoDB item (None values are left out)."""
    return {key: _serializer.serialize(value) for key, value in record.items() if value is not None}


def to_value(value):
    return _serializer.serialize(value)


def from_item(item):
    if item is None:
        return None
    return {key: _plain(_deserializer.deserialize(value)) for key, value in item.items()}
