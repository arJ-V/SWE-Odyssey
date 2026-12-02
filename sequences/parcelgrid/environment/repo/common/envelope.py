"""The event envelope: {v, type, parcel_id, occurred_at, source, payload}.

Every message between components is an envelope with a schema at schemas/<type>/v<N>.json
(docs/adr/0002-event-envelope.md). A consumer declares the envelope versions it reads in the
`accepts` list of its service.yaml; parse() refuses any other version before looking at the body.
"""

from __future__ import annotations

import json
from pathlib import Path

from common import schema, yamlite

_ROOT = Path(__file__).resolve().parents[1]
_schemas: dict = {}
_service: dict = {}


class EnvelopeError(ValueError):
    """A message that can never be processed. `reason` is the quarantine reason."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def service() -> dict:
    """The running function's own service.yaml (packaged at the top of its zip)."""
    if not _service:
        path = _ROOT / "service.yaml"
        _service.update(yamlite.load_file(path) if path.is_file() else {"accepts": []})
    return _service


def accepts() -> list[int]:
    return list(service().get("accepts") or [])


def schema_for(kind: str, version: int) -> dict | None:
    key = (kind, version)
    if key not in _schemas:
        path = _ROOT / "schemas" / kind / f"v{version}.json"
        _schemas[key] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    return _schemas[key]


def parse(raw, accepted: list[int] | None = None) -> dict:
    """Decode and validate one envelope (bytes, str or an already decoded object)."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    document = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(document, dict):
        raise EnvelopeError("invalid_envelope", "not a JSON object")
    version = document.get("v")
    allowed = accepts() if accepted is None else accepted
    if version not in allowed or isinstance(version, bool):
        raise EnvelopeError("unsupported_version", f"v={version!r} is not in accepts {allowed}")
    kind = document.get("type")
    definition = schema_for(kind, version) if isinstance(kind, str) and kind.replace("_", "").isalnum() else None
    if definition is None:
        raise EnvelopeError("unknown_type", f"no schema for type {kind!r} v{version}")
    problems = schema.errors(document, definition)
    if problems:
        raise EnvelopeError("invalid_envelope", "; ".join(problems[:5]))
    return document


def build(kind: str, version: int, *, parcel_id: str, occurred_at, source: str, payload: dict) -> dict:
    """A new envelope, checked against its own schema before it leaves the producer."""
    document = {"v": version, "type": kind, "parcel_id": parcel_id, "occurred_at": occurred_at,
                "source": source, "payload": payload}
    definition = schema_for(kind, version)
    if definition is None:
        raise EnvelopeError("unknown_type", f"no schema for type {kind!r} v{version}")
    problems = schema.errors(document, definition)
    if problems:
        raise EnvelopeError("invalid_envelope", "; ".join(problems[:5]))
    return document
