"""Two nights' (or two runs') scores side by side: `featctl score diff A B` (ADR 0011).

Growth's rule for a change to a model, a spec or a transform: run the job to a scratch file
(`score run JOB --date D --out FILE`), diff it against the night's file, and say in the change why
every difference is meant. A diff is by row id:

    added       ids only in B
    removed     ids only in A
    changed     ids in both whose score differs by more than `tolerance` (absolute), or whose action
                or fired rules differ (rule packs)
    same        the rest

`largest` lists the biggest score moves first. Files are the jobs' JSON lines; the id column is
found from the first line (the one key that is not score, model, action, rules or pack, else
`customer_id`). Lines that are neither scores nor a rule pack's (customer care's cards) are
compared whole.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from featurely.errors import UsageError
from featurely.scoring.jobs import read_output

RESULT_KEYS = {"score", "model", "action", "rules", "pack"}


@dataclasses.dataclass
class Diff:
    id_column: str
    added: list[str]
    removed: list[str]
    changed: list[tuple[str, object, object]]
    same: int

    @property
    def clean(self) -> bool:
        return not (self.added or self.removed or self.changed)

    def largest(self, n: int = 10) -> list[tuple[str, object, object]]:
        def size(item):
            _, a, b = item
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return -abs(b - a)
            return 0.0
        return sorted(self.changed, key=size)[:n]

    def as_dict(self, n: int = 10) -> dict:
        return {"id_column": self.id_column, "added": len(self.added), "removed": len(self.removed),
                "changed": len(self.changed), "same": self.same,
                "examples": {"added": self.added[:n], "removed": self.removed[:n],
                             "changed": [list(c) for c in self.largest(n)]}}


def id_column(records: list[dict]) -> str:
    for record in records:
        keys = [k for k in record if k not in RESULT_KEYS]
        if len(keys) == 1:
            return keys[0]
        if "customer_id" in record:
            return "customer_id"
        raise UsageError(f"cannot tell the id column of a line with keys {sorted(record)}")
    return "customer_id"


def _value(record: dict, column: str):
    """What is compared: the score, a rule pack's action and rules, or any other line whole."""
    rest = {k: v for k, v in record.items() if k != column}
    if "score" in rest and set(rest) <= {"score", "model"}:
        return rest["score"]
    if set(rest) <= {"action", "rules", "pack"}:
        return (rest.get("action"), tuple(rest.get("rules") or ()))
    return json.dumps(rest, sort_keys=True)


def _index(records: list[dict], column: str, where: str) -> dict[str, dict]:
    out = {}
    for record in records:
        key = record.get(column)
        if key is None:
            raise UsageError(f"{where}: a line has no {column}")
        if key in out:
            raise UsageError(f"{where}: {key} has two lines")
        out[key] = record
    return out


def diff_records(a: list[dict], b: list[dict], tolerance: float = 0.0, where=("A", "B")) -> Diff:
    column = id_column(a or b)
    left, right = _index(a, column, where[0]), _index(b, column, where[1])
    added = sorted(set(right) - set(left))
    removed = sorted(set(left) - set(right))
    changed, same = [], 0
    for key in sorted(set(left) & set(right)):
        x, y = _value(left[key], column), _value(right[key], column)
        if isinstance(x, float) and isinstance(y, float):
            moved = abs(y - x) > tolerance
        else:
            moved = x != y
        if moved:
            changed.append((key, x, y))
        else:
            same += 1
    return Diff(column, added, removed, changed, same)


def diff_files(a: Path, b: Path, tolerance: float = 0.0) -> Diff:
    for path in (a, b):
        if not Path(path).is_file():
            raise UsageError(f"no file {path}")
    return diff_records(read_output(Path(a)), read_output(Path(b)), tolerance, where=(str(a), str(b)))
