"""`featctl dataset ...`: the plugin command of the datasets registry (deploy/commands.yaml, ADR 0010).

    featctl dataset save NAME --labels CSV --refs REF[,REF...] --owner TEAM [--note TEXT] [--format parquet|csv]
    featctl dataset list [--json]
    featctl dataset show NAME [--json]
    featctl dataset reproduce NAME [--out PATH] [--json]
    featctl dataset diff NAME NAME

`reproduce` exits 0 when the rebuilt set has the saved content, 1 when it does not or cannot be
rebuilt.
"""

from __future__ import annotations

import argparse
import json

from featurely import config
from featurely.datasets import ops, store


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="featctl dataset", description="saved datasets (ADR 0010)")
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("save")
    p.add_argument("name")
    p.add_argument("--labels", required=True)
    p.add_argument("--refs", required=True)
    p.add_argument("--owner", required=True)
    p.add_argument("--note")
    p.add_argument("--format", default="parquet", choices=("parquet", "csv"))
    p = sub.add_parser("list")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show")
    p.add_argument("name")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("reproduce")
    p.add_argument("name")
    p.add_argument("--out")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("diff")
    p.add_argument("a")
    p.add_argument("b")
    return top


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    cfg = config.load()
    if args.action == "save":
        refs = [r.strip() for r in args.refs.split(",") if r.strip()]
        ops.save(cfg, args.name, args.labels, refs, args.owner, args.note, args.format)
        return 0
    if args.action == "list":
        specs = store.all_specs(cfg)
        if args.json:
            print(json.dumps([s.as_dict() for s in specs], indent=1, sort_keys=True))
            return 0
        for s in specs:
            print(f"{s.name:28} {s.saved_at:%Y-%m-%d}  {s.owner:12} rule {s.rule:12} {s.rows:6} rows  "
                  f"{', '.join(s.refs)}")
        if not specs:
            print("no saved datasets")
        return 0
    if args.action == "show":
        spec = store.get(cfg, args.name)
        if args.json:
            print(json.dumps(spec.as_dict(), indent=1, sort_keys=True))
            return 0
        for key, value in spec.as_dict().items():
            print(f"{key:15} {value}")
        return 0
    if args.action == "reproduce":
        result = ops.reproduce(cfg, args.name, args.out)
        if args.json:
            print(json.dumps(result.__dict__, indent=1, sort_keys=True))
        else:
            print("\n".join(result.lines()))
        return 0 if result.ok else 1
    print("\n".join(ops.diff(cfg, args.a, args.b)))
    return 0
