"""Plain dictionaries in, plain dictionaries out: conversion to and from DynamoDB's typed JSON.

Numbers in this system are integers (bytes, epoch seconds, versions), so they come back as int.
"""

from __future__ import annotations

from decimal import Decimal

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

_serialize = TypeSerializer().serialize
_deserialize = TypeDeserializer().deserialize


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


def to_item(record: dict) -> dict:
    return {key: _serialize(value) for key, value in record.items() if value is not None}


def from_item(item: dict | None) -> dict | None:
    if item is None:
        return None
    return {key: _plain(_deserialize(value)) for key, value in item.items()}


def value(v) -> dict:
    """One typed attribute value, for expression attribute values."""
    return _serialize(v)
