"""`featctl score ...`: the scoring framework's plugin command (ADR 0011, docs/runbooks/scoring.md).

    featctl score list [--json]                         jobs, specs and models
    featctl score show JOB [--date D] [--json]          a job's model, spec and inputs; with --date,
                                                        the manifest of that night's file
    featctl score run JOB --date D [--out FILE]         run a job (the scheduled jobs run this)
    featctl score explain JOB --date D --id ID [--json] one row: values, inputs and the model's account
    featctl score diff A B [--tolerance T] [--json]     two score files, by row id (exit 1 if they differ)
    featctl score check [--json]                        every job, spec and model loads and agrees
    featctl score transforms                            the transforms a spec can name
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from featurely import config, registry as registry_module
from featurely.errors import UsageError
from featurely.scoring import compare, jobs, models, spec as spec_module, transforms


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a day (YYYY-MM-DD)") from None


def _print(data, as_json: bool, lines: list[str]) -> None:
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True, default=str))
    else:
        print("\n".join(lines))


def cmd_list(cfg, args) -> int:
    declared = jobs.declared(cfg.repo)
    data = {"jobs": {n: {"model": j.model, "spec": j.spec, "consumer": j.consumer, "owner": j.owner,
                         "output": j.output} for n, j in declared.items()},
            "specs": spec_module.names(cfg.repo), "models": models.names(cfg.repo)}
    lines = [f"{n:<22} model {j.model:<24} spec {j.spec:<20} {j.owner}" for n, j in declared.items()]
    lines += ["", "specs:  " + ", ".join(data["specs"]), "models: " + ", ".join(data["models"])]
    _print(data, args.json, lines)
    return 0


def cmd_show(cfg, args) -> int:
    job = jobs.get(cfg.repo, args.job)
    plan = jobs.resolve(cfg.repo, job)
    data = {"job": job.name, "description": job.description, "owner": job.owner, "consumer": job.consumer,
            "model": {"name": plan.model.name, "kind": plan.model.kind, "status": plan.model.status,
                      "inputs": list(plan.model.inputs)},
            "spec": {"name": plan.spec.name, "source": plan.spec.source, "sha256": plan.spec.hash,
                     "inputs": [i.canonical() for i in plan.spec.inputs]},
            "output": job.output}
    if plan.spec.source == "sdk":
        data["spec"]["population"] = plan.spec.canonical()["population"]
    lines = [f"job {job.name} ({job.owner}): {job.description}",
             f"  model {plan.model.name} ({plan.model.kind}, {plan.model.status or 'no status'})",
             f"  spec  {plan.spec.name} (source {plan.spec.source}, sha256 {plan.spec.hash[:12]})"]
    for item in plan.spec.inputs:
        where = item.ref or f"column {item.column}"
        fold = f", fold {item.fold}" if item.fold else ""
        lines.append(f"    {item.name:<26} {where:<36} {item.transform.text}{fold}")
    lines.append(f"  output $FEATURELY_HOME/{job.output}")
    if args.date:
        path = jobs.manifest_path(job.path(cfg.home, args.date))
        if not path.is_file():
            raise UsageError(f"no manifest for {args.date} ({path}): the job has not run for that day")
        data["manifest"] = json.loads(path.read_text(encoding="utf-8"))
        lines.append(f"  {args.date}: {data['manifest']['rows']} row(s), {json.dumps(data['manifest']['summary'])}")
    _print(data, args.json, lines)
    return 0


def cmd_run(cfg, args) -> int:
    result = jobs.run(cfg, args.job, args.date, out=args.out)
    print(f"score {args.job}: {result.rows} row(s) with {result.manifest['model']} "
          f"(spec {result.manifest['spec']}) -> {result.path}")
    return 0


def cmd_explain(cfg, args) -> int:
    data = jobs.explain(cfg, args.job, args.date, args.id)
    lines = [f"{args.job} {args.id}"]
    for name, value in data["inputs"].items():
        lines.append(f"  {name:<26} {data['raw'][name]!s:>12} -> {value}")
    if "members" in data:
        lines.append(f"  members on the plan: {len(data['members'])}")
    lines.append("  " + json.dumps(data["explain"], default=str))
    _print(data, args.json, lines)
    return 0


def cmd_diff(cfg, args) -> int:
    result = compare.diff_files(args.a, args.b, args.tolerance)
    data = result.as_dict()
    lines = [f"added {data['added']}, removed {data['removed']}, changed {data['changed']}, same {data['same']}"]
    for key, before, after in result.largest():
        lines.append(f"  {key}: {before} -> {after}")
    _print(data, args.json, lines)
    return 0 if result.clean else 1


def check_all(repo: Path) -> list[str]:
    """Every problem with the repository's jobs, specs and models (empty when all is well)."""
    problems = []
    reg = registry_module.load(repo)
    try:
        declared = jobs.declared(repo)
    except UsageError as exc:
        return [str(exc)]
    used = set()
    for name, job in declared.items():
        used.add(job.spec)
        try:
            jobs.resolve(repo, job, reg)
        except UsageError as exc:
            problems.append(f"job {name}: {exc}")
    for name in spec_module.names(repo):
        if name in used:
            continue
        try:
            spec_module.load(repo, name, reg)
        except UsageError as exc:
            problems.append(f"spec {name}: {exc}")
    for name in models.names(repo):
        try:
            models.load(repo, name)
        except UsageError as exc:
            problems.append(f"model {name}: {exc}")
    return problems


def cmd_check(cfg, args) -> int:
    problems = check_all(cfg.repo)
    _print({"problems": problems}, args.json, problems or ["score check: jobs, specs and models agree"])
    return 1 if problems else 0


def cmd_transforms(cfg, args) -> int:
    for name, doc in transforms.describe():
        print(f"{name:<10} {doc}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="featctl score", description="the scoring framework (ADR 0011)")
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("list")
    q.add_argument("--json", action="store_true")
    q = sub.add_parser("show")
    q.add_argument("job")
    q.add_argument("--date", type=_date)
    q.add_argument("--json", action="store_true")
    q = sub.add_parser("run")
    q.add_argument("job")
    q.add_argument("--date", type=_date, required=True)
    q.add_argument("--out", type=Path, help="write here instead of the job's output (a scratch run)")
    q = sub.add_parser("explain")
    q.add_argument("job")
    q.add_argument("--date", type=_date, required=True)
    q.add_argument("--id", required=True, help="the row's id (an account's owner, for an accounts spec)")
    q.add_argument("--json", action="store_true")
    q = sub.add_parser("diff")
    q.add_argument("a", type=Path)
    q.add_argument("b", type=Path)
    q.add_argument("--tolerance", type=float, default=0.0)
    q.add_argument("--json", action="store_true")
    q = sub.add_parser("check")
    q.add_argument("--json", action="store_true")
    sub.add_parser("transforms")
    return p


COMMANDS = {"list": cmd_list, "show": cmd_show, "run": cmd_run, "explain": cmd_explain, "diff": cmd_diff,
            "check": cmd_check, "transforms": cmd_transforms}


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    try:
        return COMMANDS[args.cmd](config.load(), args)
    except UsageError as exc:
        print(f"featctl score: {exc}", file=sys.stderr)
        return 2
