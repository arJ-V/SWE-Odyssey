"""Validation of a JSON document against the JSON Schema subset used by schemas/.

Supported keywords: type, const, enum, required, properties, additionalProperties (boolean),
pattern, minimum, maximum, minLength, maxLength, items. Unknown keywords are refused so that a
schema never claims a check that is not made.
"""

from __future__ import annotations

import re

_KEYWORDS = {"type", "const", "enum", "required", "properties", "additionalProperties", "pattern", "minimum",
             "maximum", "minLength", "maxLength", "items", "description", "title", "$comment"}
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
    """The schema itself uses something this validator does not implement."""


def errors(document, schema: dict, path: str = "$") -> list[str]:
    """Every way `document` breaks `schema`, as readable strings (empty when it is valid)."""
    unknown = set(schema) - _KEYWORDS
    if unknown:
        raise SchemaError(f"unsupported schema keyword(s) at {path}: {sorted(unknown)}")
    found: list[str] = []
    if "type" in schema:
        wanted = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPES[name](document) for name in wanted):
            return [f"{path}: expected {' or '.join(wanted)}"]
    if "const" in schema and document != schema["const"]:
        found.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and document not in schema["enum"]:
        found.append(f"{path}: must be one of {schema['enum']!r}")
    if isinstance(document, str):
        if "pattern" in schema and not re.search(schema["pattern"], document):
            found.append(f"{path}: does not match {schema['pattern']}")
        if len(document) < schema.get("minLength", 0):
            found.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(document) > schema["maxLength"]:
            found.append(f"{path}: longer than {schema['maxLength']}")
    if _TYPES["number"](document):
        if "minimum" in schema and document < schema["minimum"]:
            found.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and document > schema["maximum"]:
            found.append(f"{path}: above {schema['maximum']}")
    if isinstance(document, dict):
        for name in schema.get("required", []):
            if name not in document:
                found.append(f"{path}: missing {name}")
        properties = schema.get("properties", {})
        for name, value in document.items():
            if name in properties:
                found += errors(value, properties[name], f"{path}.{name}")
            elif schema.get("additionalProperties") is False:
                found.append(f"{path}: unexpected field {name}")
    if isinstance(document, list) and "items" in schema:
        for position, value in enumerate(document):
            found += errors(value, schema["items"], f"{path}[{position}]")
    return found
