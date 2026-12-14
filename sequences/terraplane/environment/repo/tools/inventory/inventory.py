#!/usr/bin/env python3
"""inventory: the platform's asset register, from state.

Lists every object the repository's stacks manage, as their state objects record it, with the owning
team and tier from the catalog: one row per bucket, queue, topic, subscription, table, role,
parameter, key, alias, function and log group. Security asks for this register every quarter and
finance reads its summary by owner; both want "what do we manage", which is what state answers.

    tools/inventory/inventory.py                      # every stack, a text table
    tools/inventory/inventory.py --env prod --format csv --out /tmp/prod-assets.csv
    tools/inventory/inventory.py --summary owner      # counts per team and kind
    tools/inventory/inventory.py --state-dir ~/pulled # state files instead of tp-tfstate

It reads state objects only (tools/inventory/statefiles.py) and calls nothing else in the account; to
check that the objects still exist, `bin/planectl inventory` compares state with the account. Exit 0,
or 1 when planectl refuses a stack's state key or a state object cannot be read.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import statefiles  # noqa: E402

SUMMARIES = ("owner", "service", "env", "kind")
COLUMNS = ("env", "service", "owner", "tier", "kind", "name", "address", "state_key")


def rows_of(repo: Path, loaded: list[statefiles.Loaded], every_type: bool = False) -> list[dict]:
    rows = []
    for item in loaded:
        stack = item.stack
        owner, tier = statefiles.owner_of(repo, stack.service)
        for res in item.resources:
            kind = res.kind
            if kind is None and not every_type:
                continue
            rows.append({"env": stack.env, "service": stack.service, "owner": owner,
                         "tier": "" if tier is None else tier, "kind": kind or res.type, "name": res.name,
                         "address": res.address, "state_key": item.obj.key})
    return sorted(rows, key=lambda r: (r["env"], r["service"], r["kind"], r["name"], r["address"]))


def summary(rows: list[dict], by: str) -> dict[str, Counter]:
    found: dict[str, Counter] = {}
    for row in rows:
        found.setdefault(str(row[by]), Counter())[row["kind"]] += 1
    return dict(sorted(found.items()))


def render_text(rows, loaded, refused, by: str | None) -> str:
    lines = []
    if by:
        table = summary(rows, by)
        kinds = sorted({k for counts in table.values() for k in counts})
        body = [[by] + kinds + ["total"]]
        for key, counts in table.items():
            body.append([key] + [counts.get(k, 0) or "-" for k in kinds] + [sum(counts.values())])
        lines += statefiles.columns(body, indent=0)
    else:
        lines += statefiles.columns([[c for c in COLUMNS if c != "state_key"]] +
                                    [[r[c] for c in COLUMNS if c != "state_key"] for r in rows], indent=0)
    notes = []
    for item in loaded:
        if not item.present:
            notes.append(f"no state: {item.obj.key} ({', '.join(s.name for s in item.obj.stacks)} not applied yet)")
        if item.obj.shared_with:
            notes.append(f"shared state: {item.obj.key} is used by {item.stack.name} and "
                         f"{', '.join(item.obj.shared_with)}; its objects are listed under {item.stack.name}")
    for stack, message in refused:
        notes.append(f"refused: {stack.name}: {message}")
    if notes:
        lines += [""] + notes
    lines.append(f"inventory: {len(loaded)} state object(s), {len(rows)} object(s), {len(refused)} refused")
    return "\n".join(lines)


def render_csv(rows) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(COLUMNS), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def render_json(rows, loaded, refused, by: str | None) -> str:
    doc = {"objects": rows,
           "state_objects": [{"key": i.obj.key, "stacks": [s.name for s in i.obj.stacks], "present": i.present}
                             for i in loaded],
           "refused": [{"stack": s.name, "message": m} for s, m in refused]}
    if by:
        doc["summary"] = {"by": by, "counts": {k: dict(v) for k, v in summary(rows, by).items()}}
    return json.dumps(doc, indent=1, sort_keys=True)


def main(argv: list[str] | None = None, repo: Path = statefiles.REPO) -> int:
    parser = argparse.ArgumentParser(prog="inventory", description=__doc__.split("\n\n")[1],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    statefiles.add_arguments(parser)
    parser.add_argument("--format", choices=("text", "csv", "json"), default="text")
    parser.add_argument("--summary", choices=SUMMARIES, help="counts per owner, service, env or kind")
    parser.add_argument("--every-type", action="store_true",
                        help="also list the parts of objects (a bucket's versioning, a queue's policy)")
    args = parser.parse_args(argv)
    try:
        out = statefiles.report_path(args.out, repo)
        source = statefiles.source_from(args)
        objects, refused = statefiles.group(statefiles.select(repo, args.stack, args.env))
        loaded = statefiles.load(source, objects)
    except statefiles.ReportError as exc:
        print(f"inventory: {exc}", file=sys.stderr)
        return 1
    rows = rows_of(repo, loaded, args.every_type)
    if args.format == "csv":
        text = render_csv(rows)
    elif args.format == "json":
        text = render_json(rows, loaded, refused, args.summary)
    else:
        text = render_text(rows, loaded, refused, args.summary)
    statefiles.emit(text, out)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
