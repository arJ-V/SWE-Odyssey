"""Event contracts: contracts/events/<Event>.schema.json, checked before anything is published.

The Lambda runtime has no JSON Schema library, so this implements the subset the contracts use:
type, const, enum, required, properties, additionalProperties: false, items, minimum, minLength.
"""

import json
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parent.parent / "contracts" / "events"
MODEL = Path(__file__).resolve().parent.parent / "model"

_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list,
          "object": dict}


class ContractError(ValueError):
    pass


def load(name):
    path = CONTRACTS / f"{name}.schema.json"
    if not path.is_file():
        raise ContractError(f"no contract for event {name}")
    return json.loads(path.read_text())


def article_schema():
    return json.loads((MODEL / "article.schema.json").read_text())


def _check(value, schema, where):
    if "$ref" in schema:
        if schema["$ref"] != "article.schema.json":
            raise ContractError(f"{where}: unknown $ref {schema['$ref']}")
        schema = article_schema()
    kind = schema.get("type")
    if kind:
        kinds = kind if isinstance(kind, list) else [kind]
        ok = any((value is None) if k == "null" else
                 (isinstance(value, _TYPES[k]) and not (k in ("integer", "number") and isinstance(value, bool)))
                 for k in kinds)
        if not ok:
            raise ContractError(f"{where}: expected {'/'.join(kinds)}")
    if "const" in schema and value != schema["const"]:
        raise ContractError(f"{where}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise ContractError(f"{where}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        raise ContractError(f"{where}: shorter than {schema['minLength']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < schema.get("minimum", value):
        raise ContractError(f"{where}: below {schema['minimum']}")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise ContractError(f"{where}: missing {name}")
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in properties:
                    raise ContractError(f"{where}: unknown field {name}")
        for name, sub in properties.items():
            if name in value:
                _check(value[name], sub, f"{where}.{name}")
    if isinstance(value, list) and "items" in schema:
        for index, element in enumerate(value):
            _check(element, schema["items"], f"{where}[{index}]")


def validate(name, payload):
    """Raise ContractError unless `payload` satisfies the contract of event `name`."""
    _check(payload, load(name), name)
    return payload
