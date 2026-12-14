"""`featctl monitor ...`: the plugin command of feature monitoring (deploy/commands.yaml, ADR 0009).

    featctl monitor run [--at ISO] [--check NAME]... [--ref REF]... [--json] [--notes] [--save]
                        [--fail-on SEVERITY]
    featctl monitor online [--ref REF]... [--at ISO] [--examples N]
    featctl monitor drift REF [--dataset NAME] [--at ISO]
    featctl monitor rules [--ref REF] [--json]
    featctl monitor metrics
    featctl monitor history [--check NAME] [--metric NAME] [--ref REF] [--days N] [--json]
    featctl monitor last [--json]

`run` exits 0 whatever it found, unless `--fail-on SEVERITY` is given and an alert of that severity
or worse fired that no silence covers (exit 1); it exits 3 when a check could not run. `rules` exits
1 when deploy/monitors.yaml does not fit the registry. Usage errors exit 2.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json

from featurely import clock, config
from featurely.errors import UsageError
from featurely.monitor import alerts as alerts_module
from featurely.monitor import context as context_module
from featurely.monitor import drift, engine, history, metrics, online, report as report_module
from featurely.monitor import spec as spec_module

EXAMPLE_KINDS = ("not_loaded", "wrong_cutoff", "not_in_run")


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="featctl monitor", description="feature monitoring (ADR 0009)")
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("run", help="measure, apply the rules, print (and with --save keep) the report")
    p.add_argument("--at", metavar="ISO", help="the moment measured (default: the house clock)")
    p.add_argument("--check", action="append", default=None, choices=metrics.CHECKS)
    p.add_argument("--ref", action="append", default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--notes", action="store_true", help="print each measurement's note under its table")
    p.add_argument("--save", action="store_true", help="append to $FEATURELY_HOME/monitor/ (the nightly job)")
    p.add_argument("--fail-on", choices=spec_module.SEVERITIES, default=None)
    p = sub.add_parser("online", help="the online check, with example ids of what it counted")
    p.add_argument("--ref", action="append", default=None)
    p.add_argument("--at", metavar="ISO")
    p.add_argument("--examples", type=int, default=5)
    p = sub.add_parser("drift", help="one version's served values against a saved dataset, bin by bin")
    p.add_argument("ref")
    p.add_argument("--dataset")
    p.add_argument("--at", metavar="ISO")
    p = sub.add_parser("rules", help="the rules as they apply to each version, and what does not fit")
    p.add_argument("--ref", default=None)
    p.add_argument("--json", action="store_true")
    sub.add_parser("metrics", help="what the monitor measures")
    p = sub.add_parser("history", help="saved values of one series or all")
    p.add_argument("--check", default=None, choices=metrics.CHECKS)
    p.add_argument("--metric", default=None)
    p.add_argument("--ref", default=None)
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("last", help="the alerts of the last saved run")
    p.add_argument("--json", action="store_true")
    return top


def _at(text: str | None) -> dt.datetime | None:
    return clock.parse(text) if text else None


def cmd_run(cfg, args) -> int:
    found = engine.run(cfg, at=_at(args.at), checks=args.check, refs=args.ref)
    if args.save:
        if args.ref or args.check:
            raise UsageError("--save keeps whole runs only (no --ref or --check): trends compare like with like")
        _, path = history.save(cfg, found)
        if not args.json:
            print(f"[monitor] saved {path}", flush=True)
    if args.json:
        print(json.dumps(found.as_dict(), indent=1, sort_keys=True))
    else:
        print("\n".join(found.lines(notes=args.notes)))
    if found.errors:
        return 3
    if args.fail_on and found.worst is not None and \
            alerts_module.RANK[found.worst] >= alerts_module.RANK[args.fail_on]:
        return 1
    return 0


def cmd_online(cfg, args) -> int:
    ctx = context_module.make(cfg, at=_at(args.at), refs=args.ref)
    for version, state in online.states(ctx):
        print("\n".join(report_module.table(online.CHECK, online.measure_state(ctx, version, state)
                                            if state else [], notes=True)))
        if state is None:
            print(f"  {version.ref}: no slot in registry/registry.lock")
            continue
        for kind in EXAMPLE_KINDS:
            shown = state.examples(kind, args.examples)
            if shown:
                print(f"  {kind}: {', '.join(shown)}")
    return 0


def cmd_drift(cfg, args) -> int:
    ctx = context_module.make(cfg, at=_at(args.at), refs=[args.ref])
    version = ctx.registry.version(args.ref)
    comparison = drift.compare(ctx, version, args.dataset)
    print(f"{args.ref} at {clock.iso(ctx.at)} against {comparison.dataset or '(no dataset)'}: "
          f"PSI {comparison.value if comparison.value is not None else '-'}")
    if comparison.note:
        print(f"  {comparison.note}")
    print(f"  {comparison.reference_rows} reference row(s), {comparison.served_rows} served "
          f"({comparison.served_missing} missing before the policy)")
    print("\n".join(comparison.table()))
    return 0


def cmd_rules(cfg, args) -> int:
    ctx = context_module.make(cfg, refs=[args.ref] if args.ref else None)
    problems = spec_module.problems(ctx.spec, ctx.registry, ctx.at)
    targets = [(v.ref, v.mode) for v in ctx.versions()] + ([] if args.ref else [(None, None)])
    resolved = {ref or "(store)": [rule_dict(rule, ctx.spec.route(rule.severity, rule.owner or ctx.owner(ref)))
                                   for rule in ctx.spec.rules_for(ref, mode)]
                for ref, mode in targets}
    if args.json:
        print(json.dumps({"rules": resolved, "problems": problems,
                          "silences": [{"rule": s.rule, "ref": s.ref, "until": clock.iso(s.until), "by": s.by,
                                        "reason": s.reason} for s in ctx.spec.silences]}, indent=1, sort_keys=True))
    else:
        for ref, rules in resolved.items():
            print(ref)
            for rule in rules:
                extra = f" for {rule['for']} runs" if rule["for"] > 1 else ""
                print(f"  {rule['severity']:6} {rule['name']:26} {rule['check']}.{rule['metric']} "
                      f"{rule['when']}{extra} -> {rule['route']}")
        for silence in ctx.spec.silences:
            print(f"silence {silence.rule} {silence.ref or '(all versions)'} until {clock.iso(silence.until)} "
                  f"({silence.by}): {silence.reason}")
        for problem in problems:
            print(f"PROBLEM {problem}")
    return 1 if problems else 0


def rule_dict(rule, route: str) -> dict:
    return {"name": rule.name, "check": rule.check, "metric": rule.metric, "when": str(rule.when),
            "severity": rule.severity, "for": rule.for_runs, "owner": rule.owner, "summary": rule.summary,
            "route": route}


def cmd_metrics(cfg, args) -> int:
    for check in metrics.CHECKS:
        print(check)
        for m in metrics.of_check(check):
            print(f"  {m.name:24} {m.scope:9} {m.unit:8} {m.description}")
    return 0


def cmd_history(cfg, args) -> int:
    saved = history.load(cfg)
    since = clock.now() - dt.timedelta(days=args.days)
    rows = []
    for run in saved.runs:
        if run.at < since:
            continue
        for m in run.measurements:
            if (args.check and m.check != args.check) or (args.metric and m.metric != args.metric) \
                    or (args.ref and m.ref != args.ref):
                continue
            rows.append({"at": clock.iso(run.at), **m.as_dict()})
    if args.json:
        print(json.dumps(rows, indent=1, sort_keys=True))
        return 0
    if not rows:
        print(f"no saved measurement in the last {args.days} day(s) (`featctl monitor run --save` keeps them)")
        return 0
    for row in rows:
        value = "-" if row["value"] is None else row["value"]
        print(f"{row['at']}  {row['check']:9} {row['metric']:24} {row['ref'] or '(store)':34} {value}")
    return 0


def cmd_last(cfg, args) -> int:
    run = history.load(cfg).latest()
    if run is None:
        print("no saved run (`featctl monitor run --save`)")
        return 0
    if args.json:
        print(json.dumps({"at": clock.iso(run.at), "alerts": list(run.alerts)}, indent=1, sort_keys=True))
        return 0
    print(f"last saved run {clock.iso(run.at)}: {len(run.alerts)} alert(s)")
    for alert in run.alerts:
        state = "silenced" if alert.get("silenced") else "live"
        print(f"  {alert['severity']:6} {alert['rule']:26} {alert.get('ref') or '(store)'} ({state})")
    return 0


ACTIONS = {"run": cmd_run, "online": cmd_online, "drift": cmd_drift, "rules": cmd_rules, "metrics": cmd_metrics,
           "history": cmd_history, "last": cmd_last}


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    return ACTIONS[args.action](config.load(), args)
