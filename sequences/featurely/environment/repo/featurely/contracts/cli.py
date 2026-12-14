"""`featctl contracts ...`: the plugin command of the landing contracts (deploy/commands.yaml, ADR 0014).

    featctl contracts report [--source S]... [--since ISO] [--until ISO] [--json]
    featctl contracts check BATCH_ID [--json]
    featctl contracts show SOURCE

`report` exits 0 with or without violations (it is a report: the nightly job mails it to each
contract's owner); `check` exits 1 when the batch has a violation, so a producer's CI can call it.
"""

from __future__ import annotations

import argparse
import json

from featurely import clock, config
from featurely.contracts import report as report_module
from featurely.contracts import spec


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="featctl contracts", description="landing contracts (ADR 0014)")
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("report", help="the landed batches of a period against their contracts")
    p.add_argument("--source", action="append", default=None)
    p.add_argument("--since", metavar="ISO", help="first landing at or after (default: 7 days before --until)")
    p.add_argument("--until", metavar="ISO", help="first landing before (default: the house clock)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("check", help="one batch against its source's contract")
    p.add_argument("batch_id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="a source's contract")
    p.add_argument("source")
    return top


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    cfg = config.load()
    if args.action == "report":
        found = report_module.report(cfg, sources=args.source,
                                     since=clock.parse(args.since) if args.since else None,
                                     until=clock.parse(args.until) if args.until else None)
        if args.json:
            print(json.dumps(found.as_dict(), indent=1, sort_keys=True))
        else:
            print("\n".join(found.lines()))
        return 0
    if args.action == "check":
        source, rows = report_module.check_batch(cfg, args.batch_id)
        if args.json:
            print(json.dumps({"source": source, "batch_id": args.batch_id,
                              "violations": [r.as_dict() for r in rows]}, indent=1, sort_keys=True))
        else:
            print(f"{source} batch {args.batch_id}: {sum(r.events for r in rows)} violation(s)")
            for row in rows:
                v = row.violation
                print(f"  {v.event_type} {v.field}: {v.kind}" + (f" {v.value}" if v.value else "") + f" ({row.events})")
        return 1 if rows else 0
    contract = spec.load(cfg.repo, args.source)
    print(f"{contract.source}: contract v{contract.version}, owner {contract.owner} ({contract.path.name})")
    for event_type in contract.event_types:
        print(f"  {event_type}")
        for name, field in contract.fields_for(event_type).items():
            extra = []
            if field.enum:
                extra.append("one of " + ", ".join(field.enum))
            if field.pattern:
                extra.append(f"matches {field.pattern}")
            if field.min is not None or field.max is not None:
                extra.append(f"in [{field.min}, {field.max}]")
            print(f"    {name:14} {field.type:8} {'required' if field.required else 'optional':8} {'; '.join(extra)}")
    for rule in contract.rules:
        print(f"  rule {rule.name}: {rule.left} {rule.op} {rule.right}" + (f" ({rule.event_type})" if rule.event_type else ""))
    return 0
