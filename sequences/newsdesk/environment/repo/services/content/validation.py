"""Validation of what editors send. The article schema (model/article.schema.json) decides which
fields exist and what type each has; bookkeeping fields are never accepted from a client."""

import re

from common import contract, http

# Set by the service, never by the editor.
SERVICE_FIELDS = ("article_id", "slug", "revision", "status", "created_at", "updated_at", "published_at")
REQUIRED_ON_CREATE = ("section", "title", "body")

_SECTION = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TYPES = {"string": str, "boolean": bool, "array": list}


def section(value):
    if not isinstance(value, str) or not _SECTION.match(value):
        raise http.ApiError(400, "invalid_section")
    return value


def email(value):
    if not isinstance(value, str) or not _EMAIL.match(value):
        raise http.ApiError(400, "invalid_email")
    return value.lower()


def editable_fields(body, *, creating):
    """The editable article fields in a request body, type-checked against the schema.

    Fields the schema does not know, and fields only the service sets, are dropped.
    """
    properties = contract.article_schema()["properties"]
    fields = {}
    for name, value in body.items():
        if name not in properties or name in SERVICE_FIELDS:
            continue
        spec = properties[name]
        expected = _TYPES[spec["type"]]
        if not isinstance(value, expected):
            raise http.ApiError(400, "invalid_field", field=name)
        if spec["type"] == "string" and len(value.strip()) < spec.get("minLength", 0):
            raise http.ApiError(400, "invalid_field", field=name)
        if spec["type"] == "array" and not all(isinstance(v, str) and v.strip() for v in value):
            raise http.ApiError(400, "invalid_field", field=name)
        fields[name] = value
    if creating:
        for name in REQUIRED_ON_CREATE:
            if name not in fields:
                raise http.ApiError(400, "missing_field", field=name)
        section(fields["section"])
    elif "section" in fields:
        raise http.ApiError(400, "section_is_fixed")
    if "tags" in fields:
        fields["tags"] = [tag.strip().lower() for tag in fields["tags"]]
    return fields
