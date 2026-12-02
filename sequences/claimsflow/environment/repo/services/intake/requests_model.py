"""Checks a request body against model/api.yaml."""

from __future__ import annotations

import re
from datetime import date
from functools import lru_cache

from common import config, lines, yamlish

AMOUNT_TEXT = re.compile(r"^\d{1,10}(\.\d{1,2})?$")
CLAIM_ID = re.compile(r"^CLM-[A-Z0-9-]{4,40}$")


@lru_cache(maxsize=1)
def models() -> dict:
    return yamlish.load(config.ROOT / "model" / "api.yaml")


def padded(amount: str) -> str:
    """The amount as fixed-width text, so that amounts compare as text: "0000001200.00"."""
    whole, _, cents = amount.partition(".")
    return f"{whole.rjust(10, '0')}.{cents.ljust(2, '0')}"


def _is(kind: str, value) -> bool:
    if kind == "string":
        return isinstance(value, str) and value.strip() != ""
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "date":
        try:
            return isinstance(value, str) and bool(date.fromisoformat(value))
        except ValueError:
            return False
    if kind == "amount_text":
        return not isinstance(value, bool) and isinstance(value, (str, int, float)) and bool(AMOUNT_TEXT.match(str(value).strip()))
    if kind == "claim_id":
        return isinstance(value, str) and bool(CLAIM_ID.match(value))
    raise ValueError(f"model/api.yaml names an unknown type {kind!r}")


def _line_fields(body: dict) -> list[str]:
    return lines.fields(body["line"]) if isinstance(body.get("line"), str) else []


def check(model_name: str, body: dict) -> dict | None:
    """None when the body fits the model, else {"error", "field", "message"}."""
    model = models()[model_name]
    types = model["types"]
    for field in model.get("required") or []:
        if field not in body:
            return {"error": "missing_field", "field": field, "message": f"{field} is required"}
    for field, value in body.items():
        if field in types:
            if not _is(types[field], value):
                return {"error": "invalid_field", "field": field, "message": f"{field} must be a valid {types[field]}"}
        elif field not in _line_fields(body) and model.get("unknown_fields") == "reject":
            return {"error": "unknown_field", "field": field, "message": f"{field} is not a field of this request"}
    return None


def known(model_name: str, body: dict) -> dict:
    """The fields of the body that the model or the claim's line knows."""
    wanted = set(models()[model_name]["types"]) | set(_line_fields(body))
    return {field: value for field, value in body.items() if field in wanted}
