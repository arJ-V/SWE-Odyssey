"""ducklint's command line.

    ducklint check [--rule H2] [--model NAME] [--floor] [--project DIR] [--config FILE]
    ducklint rules
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import duckdb

from . import config as config_mod
from . import manifest as manifest_mod
from . import sqlast
from .report import Finding, summary
from .rules import FAMILIES, RULES, Context, exemptions, h1_hooks, h1_layers, h2_vendor, h3_grain, h4_metrics, h5_close

CHECKS = (h1_layers, h1_hooks, h2_vendor, h3_grain, h4_metrics, h5_close)


def build_context(project: Path, cfg: config_mod.Config) -> Context:
    m = manifest_mod.parse(project)
    vars_ = config_mod.project_file(project).get("vars") or {}
    ctx = Context(m, cfg, vars_)
    macros = sqlast.usable_macros(m.macros(m.name))
    con = duckdb.connect()
    for node in m.models():
        if node.get("language") != "sql":
            continue
        uid = node["unique_id"]
        try:
            ctx.analyses[uid] = sqlast.analyze(node["raw_code"], macros, vars_, cfg.wall_clock, False, con)
            if node.get("config", {}).get("materialized") == "incremental":
                ctx.incremental[uid] = sqlast.analyze(node["raw_code"], macros, vars_, cfg.wall_clock, True, con)
        except sqlast.RenderError as exc:
            ctx.errors[uid] = str(exc).splitlines()[0][:300]
    return ctx


def check(args: argparse.Namespace) -> int:
    project = Path(args.project).resolve()
    cfg = config_mod.load(Path(args.config) if args.config else project / "ducklint.toml")
    try:
        ctx = build_context(project, cfg)
    except manifest_mod.ParseError as exc:
        print(Finding("H1-sql", "dbt_project.yml", 0, "", "the project does not parse").text())
        print(str(exc), file=sys.stderr)
        return 1
    findings: list[Finding] = []
    for module in CHECKS:
        findings += module.check(ctx)
    findings = exemptions.apply(findings, cfg, args.floor)
    if args.rule:
        findings = [f for f in findings if f.rule == args.rule or f.rule.startswith(args.rule + "-")]
    if args.model:
        findings = [f for f in findings if f.subject == args.model or args.model in f.path]
    findings.sort()
    for f in findings:
        print(f.text())
    print(summary(len(FAMILIES), len(ctx.manifest.models()), len(ctx.manifest.sources()), findings), file=sys.stderr)
    return 1 if any(not f.waived_by for f in findings) else 0


def rules(_: argparse.Namespace) -> int:
    for family, title in FAMILIES.items():
        print(f"{family}  {title}")
        for rule, text in RULES.items():
            if rule.startswith(family + "-"):
                print(f"  {rule:<15} {text}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # bin/ducklint names the repository it sits in; otherwise the current directory.
    root = Path(os.environ.get("DUCKLINT_PROJECT") or Path.cwd())
    parser = argparse.ArgumentParser(prog="ducklint", description="The warehouse's house rules (docs/ducklint.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="check the project")
    p.add_argument("--rule", help="only this rule or family (H2, H3-contract)")
    p.add_argument("--model", help="only findings about this model or path")
    p.add_argument("--floor", action="store_true", help="skip the stale-exemption rule")
    p.add_argument("--project", default=str(root), help="the dbt project (default: the repository bin/ducklint is in)")
    p.add_argument("--config", help="the ducklint.toml to use (default: the project's)")
    p.set_defaults(func=check)
    sub.add_parser("rules", help="list the rules").set_defaults(func=rules)
    args = parser.parse_args(argv)
    return args.func(args)
