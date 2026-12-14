"""Release jobs: the only way production artifacts and rows change (ADR 0009).

A job is a file ``deploy/jobs/NNNN_<name>.yaml``::

    summary: one line for the ledger
    kind: py                 # or sql
    steps:                   # kind py: ops from nanolm/jobs/ops, run in order
      - op: build_set
        args: {source: wiki, batches: [raw/wiki/2026-04-28/]}
    sql: |                   # kind sql: statements, run in one transaction
      ...

``lmctl deploy --component jobs`` applies every job whose number is not in the ledger
(``lm.jobs_applied``), in number order, each once. A job whose number is in the ledger is skipped
when its name and content are the ledger's, and refused otherwise; a number at or below the
ledger's highest that the ledger does not have is refused too: numbers are never reused, and the
ledger is the record of what production went through.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from pathlib import Path

import yaml

from nanolm.registry import db

JOB_FILE = re.compile(r"^(?P<number>\d{4})_(?P<name>[a-z0-9_]+)\.yaml$")


class JobError(RuntimeError):
    pass


@dataclasses.dataclass
class Job:
    number: int
    name: str
    path: Path | None
    spec: dict
    sha256: str

    @property
    def label(self) -> str:
        return f"{self.number:04d}_{self.name}"

    @property
    def kind(self) -> str:
        return str(self.spec.get("kind", ""))

    @property
    def summary(self) -> str:
        return str(self.spec.get("summary", "")).strip()


def load(path: Path) -> Job:
    match = JOB_FILE.match(path.name)
    if not match:
        raise JobError(f"{path.name}: a job file is named NNNN_<name>.yaml")
    raw = path.read_bytes()
    spec = yaml.safe_load(raw) or {}
    return Job(int(match.group("number")), match.group("name"), path, spec, hashlib.sha256(raw).hexdigest())


def from_spec(number: int, name: str, spec: dict) -> Job:
    raw = yaml.safe_dump(spec, sort_keys=True).encode()
    return Job(number, name, None, spec, hashlib.sha256(raw).hexdigest())


def discover(directory: Path) -> list[Job]:
    return sorted((load(p) for p in directory.glob("*.yaml")), key=lambda j: j.number)


def plan(jobs: list[Job], conn=None) -> list[Job]:
    """The jobs to apply, in order; raises JobError for a number the ledger refuses."""
    ledger = {r["number"]: r for r in db.query("SELECT number, name, sha256 FROM lm.jobs_applied", conn=conn)}
    highest = max(ledger, default=0)
    todo = []
    seen = set()
    for job in jobs:
        if job.number in seen:
            raise JobError(f"job {job.label}: number {job.number:04d} appears twice in deploy/jobs")
        seen.add(job.number)
        applied = ledger.get(job.number)
        if applied is not None:
            if applied["name"] == job.name and applied["sha256"] == job.sha256:
                continue
            raise JobError(f"job {job.label}: number {job.number:04d} already used by applied job "
                           f"{job.number:04d} (see lmctl jobs list)")
        if job.number <= highest:
            raise JobError(f"job {job.label}: number {job.number:04d} already used by applied job "
                           f"{job.number:04d} (see lmctl jobs list)")
        todo.append(job)
    return todo


def apply(job: Job, *, log=print) -> dict:
    """Run one job and record it in the ledger, all or nothing for its registry rows."""
    from nanolm.jobs import ops  # late import: ops pull in torch

    output: dict = {"steps": []}
    with db.connect() as conn, db.bound(conn):
        with conn.transaction():
            db.execute("SELECT set_config('nanolm.audit_reason', %s, true)", (f"job {job.label}",), conn)
            if job.kind == "sql":
                sql = str(job.spec.get("sql", ""))
                if not sql.strip():
                    raise JobError(f"job {job.label}: kind sql needs sql")
                with conn.cursor() as cur:
                    cur.execute(sql)
            elif job.kind == "py":
                steps = job.spec.get("steps") or []
                if not steps:
                    raise JobError(f"job {job.label}: kind py needs steps")
                for step in steps:
                    name = step.get("op")
                    fn = ops.REGISTRY.get(name)
                    if fn is None:
                        raise JobError(f"job {job.label}: unknown op {name!r} (nanolm/jobs/ops)")
                    ctx = ops.JobContext(number=job.number, label=job.label, conn=conn, log=log)
                    log(f"[job {job.label}] {name}")
                    result = fn(ctx, **(step.get("args") or {}))
                    output["steps"].append({"op": name, "result": result})
            else:
                raise JobError(f"job {job.label}: kind must be sql or py")
            db.execute("""INSERT INTO lm.jobs_applied (number, name, kind, summary, sha256, output)
                          VALUES (%s, %s, %s, %s, %s, %s::jsonb)""",
                       (job.number, job.name, job.kind, job.summary, job.sha256, db.jsonb(output)), conn)
    return output
