"""Batch scoring jobs: a model, the input spec that feeds it, and where the night's rows go (ADR 0011).

Jobs are declared in `models/jobs.yaml`:

    jobs:
      basket-propensity:
        model: basket_propensity_v1           # featurely.scoring.models (rule packs: rules/<name>)
        spec: basket_propensity               # models/specs/<name>.yaml
        consumer: basket_propensity           # its declaration in registry/consumers.yaml
        owner: growth-ml
        output: scores/basket_propensity/{date:%Y%m%d}.jsonl    # under $FEATURELY_HOME
        description: ...

`run(cfg, name, day)` reads the spec's rows (featurely.scoring.sources), scores every row and writes
one JSON object per line, sorted by id: `{"<id column>": ..., "score": ..., "model": ...}` for a
logistic model or a scorecard, `{"<id column>": ..., "action": ..., "rules": [...], "pack": ...}` for a
rule pack. The file is written whole or not at all (a temporary file, then a rename), and next to it
`<file>.manifest.json` records what the scores were computed from: the model and the sha256 of its
file, the spec and its hash, the source's counts, the row count, a summary of the scores and the
house clock. The manifest names no customer, so erasure (ADR 0012) has nothing to do there.

Before reading anything a job checks that the spec's refs are declared for its consumer and that the
model's inputs are the spec's: a night's scores are never half computed from undeclared reads.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import string
from pathlib import Path

import yaml

from featurely import clock, registry as registry_module
from featurely.errors import UsageError
from featurely.scoring import models as models_module, sources, spec as spec_module

JOBS_FILE = Path("models") / "jobs.yaml"


class JobError(UsageError):
    """A job that is not declared, or declared wrongly."""


@dataclasses.dataclass(frozen=True)
class Job:
    name: str
    model: str
    spec: str
    consumer: str
    output: str
    owner: str = ""
    description: str = ""

    def path(self, home: Path, day: dt.date) -> Path:
        return Path(home) / self.output.format(date=day)


@dataclasses.dataclass
class Result:
    job: Job
    path: Path
    rows: int
    manifest: dict


def declared(repo: Path) -> dict[str, Job]:
    """Every job of models/jobs.yaml, by name."""
    path = Path(repo) / JOBS_FILE
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    out = {}
    for name, item in sorted((data.get("jobs") or {}).items()):
        item = item or {}
        missing = [k for k in ("model", "spec", "consumer", "output") if not item.get(k)]
        if missing:
            raise JobError(f"{JOBS_FILE}: job {name} needs {', '.join(missing)}")
        output = str(item["output"])
        _check_output(name, output)
        out[name] = Job(name=name, model=str(item["model"]), spec=str(item["spec"]),
                        consumer=str(item["consumer"]), output=output, owner=str(item.get("owner") or ""),
                        description=" ".join(str(item.get("description") or "").split()))
    return out


def _check_output(name: str, output: str) -> None:
    fields = [f for _, f, _, _ in string.Formatter().parse(output) if f is not None]
    if fields != ["date"]:
        raise JobError(f"{JOBS_FILE}: job {name}: output names the day once, as {{date:...}} (got {fields})")
    if output.startswith("/") or ".." in Path(output).parts:
        raise JobError(f"{JOBS_FILE}: job {name}: output is relative to FEATURELY_HOME and stays inside it")
    if not output.endswith(".jsonl"):
        raise JobError(f"{JOBS_FILE}: job {name}: output is a JSON lines file (.jsonl)")


def get(repo: Path, name: str) -> Job:
    jobs = declared(repo)
    if name not in jobs:
        raise JobError(f"no scoring job {name!r} in {JOBS_FILE}; jobs: {', '.join(jobs) or 'none'}")
    return jobs[name]


@dataclasses.dataclass
class Plan:
    """A job resolved against the repository: its model, its spec, the id column it writes."""

    job: Job
    model: object
    spec: spec_module.InputSpec
    id_column: str


def resolve(repo: Path, job: Job, reg: registry_module.Registry | None = None) -> Plan:
    reg = reg or registry_module.load(repo)
    spec = spec_module.load(repo, job.spec, reg)
    spec_module.check_declared(spec, job.consumer, reg)
    model = models_module.load(repo, job.model)
    models_module.check_inputs(model, spec)
    id_column = (reg.entities.get(spec.entity) or {}).get("id_column") or "id"
    return Plan(job=job, model=model, spec=spec, id_column=id_column)


def summary(model, records: list[dict]) -> dict:
    """Score quantiles (scores) or action counts (rule packs), for the manifest and `score show`."""
    if getattr(model, "kind", "") == "rule_pack":
        counts: dict[str, int] = {}
        for record in records:
            counts[record["action"]] = counts.get(record["action"], 0) + 1
        return {"actions": dict(sorted(counts.items()))}
    scores = sorted(r["score"] for r in records)
    if not scores:
        return {"scores": 0}
    pick = lambda q: scores[min(len(scores) - 1, int(q * len(scores)))]  # noqa: E731
    return {"scores": len(scores), "min": scores[0], "p10": pick(0.10), "p50": pick(0.50), "p90": pick(0.90),
            "max": scores[-1], "mean": sum(scores) / len(scores)}


def score(plan: Plan, frame: sources.Frame) -> list[dict]:
    return [plan.model.record(row_id, row, plan.id_column) for row_id, row in frame.rows.items()]


def write(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.part")
    with open(temp, "w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")
    os.replace(temp, path)


def manifest_path(path: Path) -> Path:
    return path.with_name(path.name + ".manifest.json")


def run(cfg, name: str, day: dt.date, *, client=None, directory=None, out: Path | None = None) -> Result:
    """Run job `name` for `day`; `out` writes somewhere else than the job's output (a dry run's
    scratch file). `client` and `directory` are for tests."""
    job = get(cfg.repo, name)
    plan = resolve(cfg.repo, job)
    frame = sources.read(cfg, plan.spec, day, client=client, directory=directory)
    records = score(plan, frame)
    path = Path(out) if out else job.path(cfg.home, day)
    write(path, records)
    manifest = {"job": job.name, "day": day.isoformat(), "at": clock.iso(clock.now()),
                "model": plan.model.name, "model_kind": plan.model.kind, "model_sha256": plan.model.digest,
                "spec": plan.spec.name, "spec_sha256": plan.spec.hash, "source": plan.spec.source,
                "rows": len(records), "stats": frame.stats, "summary": summary(plan.model, records)}
    manifest_path(path).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return Result(job=job, path=path, rows=len(records), manifest=manifest)


def explain(cfg, name: str, day: dt.date, row_id: str, *, client=None, directory=None) -> dict:
    """One row of job `name`: the values before and after their transforms and the model's account
    of its score (contributions, points or rules), without writing anything."""
    job = get(cfg.repo, name)
    plan = resolve(cfg.repo, job)
    frame = sources.read(cfg, plan.spec, day, client=client, directory=directory, only=[row_id])
    if row_id not in frame.rows:
        raise UsageError(f"job {name}: {row_id} is not a row of spec {plan.spec.name} "
                         "(not in its population, or a member profile of an account)")
    out = {"job": name, plan.id_column: row_id, "raw": frame.raw[row_id], "inputs": frame.rows[row_id],
           "explain": plan.model.explain(frame.rows[row_id])}
    if frame.members:
        out["members"] = frame.members.get(row_id, [])
    return out


def read_output(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
