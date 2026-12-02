"""A JSON Schema validator for the contracts in this repository (the Lambda runtime ships none).

Supported keywords: type, enum, const, required, properties, additionalProperties, items,
minItems, maxItems, minimum, maximum, exclusiveMinimum, exclusiveMaximum, minLength, maxLength,
pattern, allOf, anyOf, oneOf and local $ref (#/definitions/..., #/$defs/...). Other keywords
(title, description, format, $schema, $id, examples) are ignored.
"""

from __future__ import annotations

import re

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class SchemaError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def validate(instance, schema: dict) -> list[str]:
    """Every way `instance` breaks `schema`, as readable strings (empty when it conforms)."""
    errors: list[str] = []
    _check(instance, schema, schema, "$", errors)
    return errors


def check(instance, schema: dict) -> None:
    errors = validate(instance, schema)
    if errors:
        raise SchemaError(errors)


def _resolve(ref: str, root: dict) -> dict:
    if not ref.startswith("#/"):
        raise SchemaError([f"unsupported $ref {ref!r}"])
    node = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _check(value, schema, root, where: str, errors: list[str]) -> None:
    if schema is True or schema == {}:
        return
    if schema is False:
        errors.append(f"{where}: not allowed")
        return
    if "$ref" in schema:
        _check(value, _resolve(schema["$ref"], root), root, where, errors)
    wanted = schema.get("type")
    if wanted is not None:
        names = wanted if isinstance(wanted, list) else [wanted]
        if not any(_TYPES.get(name, lambda v: False)(value) for name in names):
            errors.append(f"{where}: expected {' or '.join(names)}, found {type(value).__name__}")
            return
    if "const" in schema and value != schema["const"]:
        errors.append(f"{where}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} is not one of {schema['enum']!r}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{where}: shorter than {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{where}: longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{where}: does not match {schema['pattern']!r}")
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{where}: less than {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{where}: greater than {schema['maximum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{where}: not greater than {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{where}: not less than {schema['exclusiveMaximum']}")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{where}: missing {name!r}")
        for name, item in value.items():
            if name in properties:
                _check(item, properties[name], root, f"{where}.{name}", errors)
            elif "additionalProperties" in schema:
                extra = schema["additionalProperties"]
                if extra is False:
                    errors.append(f"{where}: unexpected property {name!r}")
                elif isinstance(extra, dict):
                    _check(item, extra, root, f"{where}.{name}", errors)
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{where}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{where}: more than {schema['maxItems']} items")
        if isinstance(schema.get("items"), (dict, bool)):
            for index, item in enumerate(value):
                _check(item, schema["items"], root, f"{where}[{index}]", errors)
    for sub in schema.get("allOf", []):
        _check(value, sub, root, where, errors)
    if "anyOf" in schema and not any(not _collect(value, sub, root, where) for sub in schema["anyOf"]):
        errors.append(f"{where}: matches none of anyOf")
    if "oneOf" in schema and sum(1 for sub in schema["oneOf"] if not _collect(value, sub, root, where)) != 1:
        errors.append(f"{where}: must match exactly one of oneOf")


def _collect(value, schema, root, where) -> list[str]:
    errors: list[str] = []
    _check(value, schema, root, where, errors)
    return errors
