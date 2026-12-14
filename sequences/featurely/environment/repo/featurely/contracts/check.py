"""Checking landed events against their source's contract (ADR 0014).

check_event() gives the violations of one event; Tally collects them over many events the way the
report shows them: one row per (source, event type, field, kind, value), with how many events, the
first and last time the producer stamped on them, and a few batch ids where it was seen.

Violation kinds:

    missing        a required field is absent (or null)
    type           the value is not of the field's type
    unknown_value  a string outside the field's enum (the value is reported)
    pattern        a string that does not match the field's pattern
    range          a number outside [min, max]; an epoch_ms outside 2015-2035
    unknown_type   an event type the contract does not define (the value is reported)
    unknown_field  a field neither common nor of the event's type
    rule           a cross-field rule that does not hold (the rule's name is reported as the field)

Values are only reported for unknown_value and unknown_type: they are enum-like, few, and what an
owner needs to see. Other kinds never echo a value, so a report does not leak customer data.
"""

from __future__ import annotations

import dataclasses
import operator

from featurely.contracts.spec import EPOCH_MS_RANGE, Contract, Field

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq,
       "!=": operator.ne}
SAMPLE_BATCHES = 3


@dataclasses.dataclass(frozen=True)
class Violation:
    source: str
    event_type: str
    field: str
    kind: str
    value: str | None = None

    @property
    def key(self) -> tuple:
        return (self.source, self.event_type, self.field, self.kind, self.value or "")


def _type_ok(field: Field, value) -> bool:
    if field.type == "string":
        return isinstance(value, str)
    if field.type in ("int", "epoch_ms"):
        return isinstance(value, int) and not isinstance(value, bool)
    if field.type == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if field.type == "bool":
        return isinstance(value, bool)
    return False


def _field_violations(contract: Contract, event_type: str, field: Field, value) -> list[Violation]:
    out = []

    def add(kind, shown=None):
        out.append(Violation(contract.source, event_type, field.name, kind, shown))

    if not _type_ok(field, value):
        add("type")
        return out
    if field.enum is not None and value not in field.enum:
        add("unknown_value", str(value))
    pattern = field.compiled()
    if pattern is not None and not pattern.fullmatch(value):
        add("pattern")
    if field.type == "epoch_ms" and not EPOCH_MS_RANGE[0] <= value < EPOCH_MS_RANGE[1]:
        add("range")
    elif field.type in ("int", "epoch_ms", "float"):
        if (field.min is not None and value < field.min) or (field.max is not None and value > field.max):
            add("range")
    return out


def check_event(contract: Contract, event: dict) -> list[Violation]:
    """The violations of one event against its source's contract."""
    raw_type = event.get("type")
    event_type = raw_type if isinstance(raw_type, str) else "?"
    out: list[Violation] = []
    if event_type not in contract.types:
        out.append(Violation(contract.source, event_type, "type", "unknown_type", event_type))
        fields = dict(contract.common)
    else:
        fields = contract.fields_for(event_type)
    for name, field in fields.items():
        if name == "type" and event_type not in contract.types:
            continue
        value = event.get(name)
        if value is None:
            if field.required:
                out.append(Violation(contract.source, event_type, name, "missing"))
            continue
        out += _field_violations(contract, event_type, field, value)
    for name in event:
        if name not in fields and event_type in contract.types:
            out.append(Violation(contract.source, event_type, name, "unknown_field"))
    for rule in contract.rules:
        if rule.event_type is not None and rule.event_type != event_type:
            continue
        left, right = event.get(rule.left), event.get(rule.right)
        if left is None or right is None:
            continue
        try:
            holds = OPS[rule.op](left, right)
        except TypeError:
            holds = False
        if not holds:
            out.append(Violation(contract.source, event_type, rule.name, "rule"))
    return out


@dataclasses.dataclass
class Row:
    violation: Violation
    events: int = 0
    first_ms: int | None = None
    last_ms: int | None = None
    batches: list[str] = dataclasses.field(default_factory=list)

    def as_dict(self) -> dict:
        v = self.violation
        return {"source": v.source, "event_type": v.event_type, "field": v.field, "kind": v.kind, "value": v.value,
                "events": self.events, "first_ms": self.first_ms, "last_ms": self.last_ms, "batches": self.batches}


class Tally:
    """Violations collected over events, with the counts the report prints."""

    def __init__(self) -> None:
        self.rows: dict[tuple, Row] = {}
        self.events = 0
        self.batches = 0
        self.clean_batches = 0

    def add_batch(self, contract: Contract, batch_id: str, events: list[dict]) -> int:
        """Check one batch; the number of its events with at least one violation."""
        self.batches += 1
        bad = 0
        for event in events:
            self.events += 1
            found = check_event(contract, event)
            if found:
                bad += 1
            when = event.get("time_ms") if isinstance(event.get("time_ms"), int) else None
            for violation in found:
                row = self.rows.setdefault(violation.key, Row(violation))
                row.events += 1
                if when is not None:
                    row.first_ms = when if row.first_ms is None else min(row.first_ms, when)
                    row.last_ms = when if row.last_ms is None else max(row.last_ms, when)
                if batch_id not in row.batches and len(row.batches) < SAMPLE_BATCHES:
                    row.batches.append(batch_id)
        if not bad:
            self.clean_batches += 1
        return bad

    def sorted_rows(self) -> list[Row]:
        return sorted(self.rows.values(), key=lambda r: (r.violation.source, -r.events, r.violation.key))
