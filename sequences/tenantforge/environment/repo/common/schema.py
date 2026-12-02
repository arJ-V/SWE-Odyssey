"""A small validator for the contract files in contracts/ (a subset of JSON Schema).

Supported: "type" (object, string, integer, number, boolean, array), "required", "properties",
"enum", "pattern", "minimum", "maximum" and "additionalProperties": false. That is all the
contracts use; anything else in a contract file is ignored.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
_TYPES = {"object": dict, "string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}


class ContractError(ValueError):
    pass


def load(relative: str) -> dict:
    return json.loads((CONTRACTS / relative).read_text())


def validate(value, schema: dict, where: str = "$") -> None:
    kind = schema.get("type")
    if kind:
        if not isinstance(value, _TYPES[kind]) or (kind in ("integer", "number") and isinstance(value, bool)):
            raise ContractError(f"{where}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ContractError(f"{where}: {value!r} is not one of {schema['enum']}")
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        raise ContractError(f"{where}: {value!r} does not match {schema['pattern']}")
    if "minimum" in schema and isinstance(value, (int, float)) and value < schema["minimum"]:
        raise ContractError(f"{where}: {value!r} is below {schema['minimum']}")
    if "maximum" in schema and isinstance(value, (int, float)) and value > schema["maximum"]:
        raise ContractError(f"{where}: {value!r} is above {schema['maximum']}")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                raise ContractError(f"{where}: missing {name!r}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            if extra:
                raise ContractError(f"{where}: unexpected {', '.join(extra)}")
        for name, sub in properties.items():
            if name in value:
                validate(value[name], sub, f"{where}.{name}")
