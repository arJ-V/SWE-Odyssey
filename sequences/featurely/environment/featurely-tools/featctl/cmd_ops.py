# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl schedule list [--json]`, `featctl run CONSUMER [ARGS...]` and plugin commands."""

from __future__ import annotations

import json
import re

import yaml

from featctl import child
from featctl.context import Context, ToolError

CONSUMER = re.compile(r"^[a-z][a-z0-9_]*$")


def schedule_list(ctx: Context, args) -> int:
    with open(ctx.repo / "deploy" / "schedule.yaml", encoding="utf-8") as handle:
        jobs = (yaml.safe_load(handle) or {}).get("jobs") or []
    if args.json:
        print(json.dumps({"jobs": jobs}, indent=2, sort_keys=True))
        return 0
    for job in jobs:
        after = f" (after {job['after']})" if job.get("after") else ""
        off = "  [disabled]" if job.get("enabled") is False else ""
        print(f"{job.get('name', '?'):16} {str(job.get('at', '')):12} {job.get('run', '')}{after}{off}")
    return 0


def run_consumer(ctx: Context, args) -> int:
    name = args.consumer
    if not CONSUMER.match(name) or not (ctx.repo / "consumers" / name / "main.py").is_file():
        raise ToolError(f"no consumer {name!r} (consumers/<name>/main.py)", 2)
    return child.run_main(ctx, f"consumers.{name}.main:main", list(args.args))


def run_plugin(ctx: Context, plugin, argv: list[str]) -> int:
    return child.run_main(ctx, plugin.entry, argv)
