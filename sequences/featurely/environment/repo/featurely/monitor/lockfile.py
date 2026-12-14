"""What registry/registry.lock says about a published version, as the monitor reads it (ADR 0001).

The lock is written by `featctl publish` only; the monitor reads it and never writes it. The latest
record of an entry is authoritative: the last of its `amendments`, else the entry itself. A record
carries the version's definition hash (`sha256`) and its `slot`, the templates over `{entity}`,
`{day}` and `{input}` that say where any reader finds the version in the online store:

    batch      {"value": [key, field], "cutoff": [key, field]}
    streaming  {"counters": [key, field]}

The monitor reads the online store at the slots the lock records, as Risk's order service does,
rather than at whatever the encoder builds today: a value the lock's readers cannot find is a value
they do not get. `Slot.value_at`, `cutoff_at` and `counters_at` fill a template in for one entity
(and day and input). The templates come from the lock file itself; nothing here spells a key.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from featurely.errors import UsageError

LOCK_FILE = Path("registry") / "registry.lock"

ENTITY, DAY, INPUT = "{entity}", "{day}", "{input}"


@dataclasses.dataclass(frozen=True)
class Slot:
    """A version's slot as the lock records it: (key template, field template) pairs by role."""

    value: tuple[str, str] | None = None
    cutoff: tuple[str, str] | None = None
    counters: tuple[str, str] | None = None

    @classmethod
    def from_record(cls, slot: dict | None) -> "Slot | None":
        if not slot:
            return None
        pairs = {}
        for role in ("value", "cutoff", "counters"):
            pair = slot.get(role)
            if pair is not None:
                if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
                    raise UsageError(f"{LOCK_FILE}: slot role {role} is not a [key, field] pair: {pair!r}")
                pairs[role] = (str(pair[0]), str(pair[1]))
        return cls(**pairs)

    @property
    def kind(self) -> str:
        return "streaming" if self.counters else "batch"

    def as_dict(self) -> dict:
        return {role: list(pair) for role, pair in
                (("value", self.value), ("cutoff", self.cutoff), ("counters", self.counters)) if pair}

    # --- filled in for one entity ----------------------------------------------------------------
    def value_at(self, entity_id: str) -> tuple[str, str]:
        """(key, field) holding the entity's value."""
        if self.value is None:
            raise UsageError("a streaming version's slot has no value role")
        return _fill(self.value, entity_id)

    def cutoff_at(self, entity_id: str) -> tuple[str, str]:
        """(key, field) holding the cutoff of the run the entity's value came from."""
        if self.cutoff is None:
            raise UsageError("a streaming version's slot has no cutoff role")
        return _fill(self.cutoff, entity_id)

    def counters_at(self, entity_id: str, day: str, input_name: str) -> tuple[str, str]:
        """(key, field) holding the entity's counter of `input_name` on UTC day `day` (yyyymmdd)."""
        if self.counters is None:
            raise UsageError("a batch version's slot has no counters role")
        return _fill(self.counters, entity_id, day, input_name)

    def same_hash(self) -> bool:
        """True when value and cutoff live in the same hash (one HMGET reads both)."""
        return self.value is not None and self.cutoff is not None and self.value[0] == self.cutoff[0]


def _fill(pair: tuple[str, str], entity_id: str, day: str = "", input_name: str = "") -> tuple[str, str]:
    key, field = pair
    out = []
    for template in (key, field):
        out.append(template.replace(ENTITY, entity_id).replace(DAY, day).replace(INPUT, input_name))
    return out[0], out[1]


@dataclasses.dataclass(frozen=True)
class Record:
    """The latest lock record of one published version."""

    ref: str
    sha256: str
    slot: Slot | None
    published_at: str
    amendments: int
    reason: str | None = None      # the latest amendment's reason, when there is one

    @property
    def amended(self) -> bool:
        return self.amendments > 0


class Lock:
    def __init__(self, records: dict[str, Record]) -> None:
        self.records = records

    def __contains__(self, ref: str) -> bool:
        return ref in self.records

    def get(self, ref: str) -> Record | None:
        return self.records.get(ref)

    def record(self, ref: str) -> Record:
        try:
            return self.records[ref]
        except KeyError:
            raise UsageError(f"{ref} is not published: no entry in {LOCK_FILE}") from None

    def slot(self, ref: str) -> Slot | None:
        return self.record(ref).slot


def parse(data: dict) -> Lock:
    records = {}
    for ref, entry in sorted((data.get("versions") or {}).items()):
        entry = entry or {}
        amendments = list(entry.get("amendments") or [])
        latest = amendments[-1] if amendments else entry
        records[ref] = Record(ref=ref, sha256=str(latest.get("sha256") or ""),
                              slot=Slot.from_record(latest.get("slot")),
                              published_at=str(entry.get("published_at") or ""),
                              amendments=len(amendments),
                              reason=str(latest.get("reason")) if amendments and latest.get("reason") else None)
    return Lock(records)


def load(repo: Path) -> Lock:
    path = Path(repo) / LOCK_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise UsageError(f"no {LOCK_FILE} in {repo}") from None
    except json.JSONDecodeError as exc:
        raise UsageError(f"{LOCK_FILE} is not JSON ({exc})") from None
    return parse(data)
