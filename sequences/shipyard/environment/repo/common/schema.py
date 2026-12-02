"""A small validator for the event contracts in contracts/events/.

A contract is a JSON file: {"detail_type", "version", "required": [...], "properties": {name:
{"type": "string"|"integer"|"number"|"boolean"|"object"|"array", "enum": [...]}}}. Fields that
the contract does not list are refused, so a producer cannot grow an event without a new version.
"""

from __future__ import annotations

_TYPES = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
}


def problems(contract: dict, detail: dict) -> list[str]:
    """Why `detail` does not satisfy `contract` (empty when it does)."""
    found = [f"missing required field {name}" for name in contract.get("required", []) if name not in detail]
    properties = contract.get("properties", {})
    for name, value in detail.items():
        rule = properties.get(name)
        if rule is None:
            found.append(f"field {name} is not in the contract")
            continue
        if not _TYPES[rule["type"]](value):
            found.append(f"field {name} is not of type {rule['type']}")
        elif "enum" in rule and value not in rule["enum"]:
            found.append(f"field {name} has value {value!r}, not one of {rule['enum']}")
    return found
