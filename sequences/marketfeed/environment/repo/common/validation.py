"""Validation shared by the API and the importer."""

from __future__ import annotations

import re

from common import regions

SKU = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,39}$")


class Invalid(ValueError):
    """A request or row that breaks a rule. `reason` is a short code, `detail` says what was seen."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def sku(value) -> str:
    if not isinstance(value, str) or not SKU.match(value):
        raise Invalid("bad_sku", repr(value))
    return value


def scope(value) -> str:
    if not isinstance(value, str) or not regions.is_scope(value):
        raise Invalid("bad_region", repr(value))
    return value


def region(value) -> str:
    if not isinstance(value, str) or not regions.is_region(value):
        raise Invalid("bad_region", repr(value))
    return value


def check_schema(schema: dict, value, path: str = "body") -> None:
    """Check `value` against the subset of JSON Schema the API contract uses. Raises Invalid."""
    kinds = schema.get("type")
    if kinds:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        matches = {
            "object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": isinstance(value, bool), "null": value is None,
        }
        if not any(matches.get(kind, False) for kind in kinds):
            raise Invalid("bad_request", f"{path} must be {' or '.join(kinds)}")
    if "enum" in schema and value not in schema["enum"]:
        raise Invalid("bad_request", f"{path} must be one of {schema['enum']}")
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise Invalid("bad_request", f"{path} does not match {schema['pattern']}")
        if len(value) > schema.get("maxLength", len(value)) or len(value) < schema.get("minLength", 0):
            raise Invalid("bad_request", f"{path} has a bad length")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            raise Invalid("bad_request", f"{path} is out of range")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                raise Invalid("bad_request", f"{path}.{name} is required")
        properties = schema.get("properties", {})
        for name, item in value.items():
            if name in properties:
                check_schema(properties[name], item, f"{path}.{name}")
            elif schema.get("additionalProperties") is False:
                raise Invalid("bad_request", f"{path}.{name} is not allowed")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            check_schema(schema["items"], item, f"{path}[{index}]")
