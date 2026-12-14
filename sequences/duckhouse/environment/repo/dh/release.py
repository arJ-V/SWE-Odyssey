"""Release steps (docs/adr/0008-release-steps.md): changes to relations that already hold production rows.

A step is a file in releases/, `NNNN_<what>.sql` or `NNNN_<what>.yml`, applied once per warehouse and
recorded in the ledger (ops.releases) with its number, name and sha256.

- SQL steps run in one transaction with their ledger row. The first lines may say when the step runs:
  `-- phase: pre` (before the models are built; the default) or `-- phase: post` (after).
- YAML steps are dh operations:
      op: backfill            re-derive an incremental fact from `from` (default: the landing window)
      fact: fct_product_events
      from: 2026-01-31        optional
      phase: post             the default for backfill
  or
      op: drop                drop a relation (table or view), if it exists
      relation: legacy.some_table
      phase: pre              the default for drop

Before anything is applied, every step in releases/ is checked against the ledger:
- applied with the same name and checksum: skipped (a deploy of the same tree changes nothing);
- applied under its number with another name or checksum: refused (an applied step never changes);
- not applied, but numbered at or below the highest applied number: refused (numbers only go up, and
  a number is never reused, even for a step pruned from the tree).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import ledger, releases_dir

NAME = re.compile(r"^(\d{4})_[a-z0-9][a-z0-9_]*\.(sql|yml)$")
PHASE = re.compile(r"^\s*--\s*phase:\s*(pre|post)\s*$", re.M)
OPS = {"backfill": "post", "drop": "pre"}


class Refused(Exception):
    pass


@dataclass
class Step:
    number: int
    name: str
    path: Path
    sha256: str
    phase: str
    op: dict | None          # None for SQL

    def describe(self) -> str:
        return f"{self.name} ({self.phase})"


def load(path: Path) -> Step:
    match = NAME.match(path.name)
    if not match:
        raise Refused(f"releases/{path.name}: a step is named NNNN_<what>.sql or NNNN_<what>.yml")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if match.group(2) == "sql":
        phase = PHASE.search(data.decode())
        return Step(int(match.group(1)), path.name, path, sha, phase.group(1) if phase else "pre", None)
    op = yaml.safe_load(data) or {}
    if not isinstance(op, dict) or op.get("op") not in OPS:
        raise Refused(f"releases/{path.name}: `op` must be one of {', '.join(sorted(OPS))}")
    phase = str(op.get("phase") or OPS[op["op"]])
    if phase not in ("pre", "post"):
        raise Refused(f"releases/{path.name}: phase must be pre or post")
    return Step(int(match.group(1)), path.name, path, sha, phase, op)


def steps(folder: Path | None = None) -> list[Step]:
    folder = folder or releases_dir()
    if not folder.is_dir():
        return []
    found = [load(p) for p in sorted(folder.iterdir()) if p.is_file() and p.suffix in (".sql", ".yml")]
    numbers = [s.number for s in found]
    for n in sorted(set(numbers)):
        if numbers.count(n) > 1:
            raise Refused(f"releases/: two steps numbered {n:04d}")
    return sorted(found, key=lambda s: s.number)


def plan(found: list[Step] | None = None) -> list[Step]:
    """The steps still to apply, in order; raises Refused when the tree and the ledger disagree."""
    found = steps() if found is None else found
    done = ledger.applied()
    highest = max(done) if done else 0
    pending = []
    for step in found:
        if step.number in done:
            name, sha, _, at = done[step.number]
            if name == step.name and sha == step.sha256:
                continue
            raise Refused(f"step {step.number:04d} was applied as {name} (sha256 {sha[:12]}) on {ledger.stamp(at)}; "
                          f"releases/{step.name} is not that step, and an applied step never changes. Restore the "
                          "warehouse (rm -rf warehouse && bin/dh deploy --all) if this working copy ran an older "
                          "version of it")
        if step.number <= highest:
            raise Refused(f"releases/{step.name} is not applied, but the ledger is at {highest:04d}: a new step takes "
                          f"a number above the highest applied one, and numbers are never reused (bin/dh releases)")
        pending.append(step)
    return pending


def apply(step: Step, run: ledger.Run) -> str:
    """Apply one step and record it; returns what it did."""
    if step.op is None:
        sql = step.path.read_text()
        with ledger.connect() as con:
            con.execute("begin")
            try:
                con.execute(sql)
                con.execute("insert into ops.releases values (?, ?, ?, ?, ?, ?)",
                            [step.number, step.name, step.sha256, step.phase, ledger.run_time(), run.id])
                con.execute("commit")
            except Exception:
                con.execute("rollback")
                raise
        return "applied"
    if step.op["op"] == "drop":
        relation = str(step.op.get("relation") or "")
        if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", relation):
            raise Refused(f"releases/{step.name}: relation must be <schema>.<name>")
        schema, name = relation.split(".")
        with ledger.connect() as con:
            con.execute("begin")
            kind = con.execute("select table_type from information_schema.tables where table_schema = ? and table_name = ?",
                               [schema, name]).fetchone()
            if kind:
                con.execute(f'drop {"view" if kind[0] == "VIEW" else "table"} "{schema}"."{name}"')
            con.execute("insert into ops.releases values (?, ?, ?, ?, ?, ?)",
                        [step.number, step.name, step.sha256, step.phase, ledger.run_time(), run.id])
            con.execute("commit")
        return f"dropped {relation}" if kind else f"{relation} did not exist"
    from . import backfill
    fact = str(step.op.get("fact") or "fct_product_events")
    start = step.op.get("from")
    code, detail = backfill.backfill(fact, str(start) if start else None)
    if code != 0:
        raise Refused(f"releases/{step.name}: {detail}")
    with ledger.connect() as con:
        con.execute("insert into ops.releases values (?, ?, ?, ?, ?, ?)",
                    [step.number, step.name, step.sha256, step.phase, ledger.run_time(), run.id])
    return detail


def run_phase(pending: list[Step], phase: str, run: ledger.Run) -> list[str]:
    done = []
    for step in pending:
        if step.phase != phase:
            continue
        print(f"dh deploy: release step {step.describe()} ...", flush=True)
        what = apply(step, run)
        print(f"dh deploy: release step {step.name}: {what}", flush=True)
        done.append(step.name)
    return done


def show() -> int:
    """`dh releases`: the ledger, then the steps in releases/ that are not applied yet."""
    done = ledger.applied()
    print("applied (ops.releases):")
    for number, (name, sha, phase, at) in sorted(done.items()):
        print(f"  {number:04d}  {name:<44} {phase:<4}  {ledger.stamp(at)}  {sha[:12]}")
    if not done:
        print("  (none)")
    try:
        pending = plan()
    except Refused as exc:
        print(f"releases/: refused: {exc}")
        return 1
    print("pending (releases/):")
    for step in pending:
        print(f"  {step.number:04d}  {step.name:<44} {step.phase}")
    if not pending:
        print("  (none)")
    return 0
