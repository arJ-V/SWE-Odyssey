#!/usr/bin/env python3
"""costreport: what the stacks cost before anyone uses them, by owner, service and environment.

Finance allocates the bill by the three tags the catalog sets (ADR 0010). This report gives each
owning team the part of its bill that does not depend on traffic: customer-managed keys, provisioned
table capacity, advanced parameters, alarms; and counts the objects whose price is usage alone
(buckets, queues, topics, on-demand tables, functions, log groups), so a team can see what it owns
before the invoice says what it used. Three forms:

    tools/costreport/costreport.py                          # every stack, from state, by owner
    tools/costreport/costreport.py --by service --env prod
    tools/costreport/costreport.py --plan-json /tmp/plans/prod-orders.json
                                                            # what a planned change adds or removes
    tools/costreport/costreport.py --compare /tmp/2026-11.json /tmp/2026-12.json
                                                            # two saved --format json reports

Prices are in tools/costreport/prices.yaml (list prices, reviewed twice a year). State is read through
tools/inventory/statefiles.py; a plan JSON is the file `bin/planectl plan <stack> --json-out` writes.
Exit 0, or 1 when a stack is refused or an input cannot be read.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "inventory"))

import statefiles  # noqa: E402
import yaml  # noqa: E402

BY = ("owner", "service", "env")


class Prices:
    def __init__(self, doc: dict):
        self.doc = doc
        self.hours = float(doc.get("hours_per_month", 730))
        self.fixed = doc.get("fixed") or {}
        self.provisioned = doc.get("dynamodb_provisioned") or {}
        self.usage = doc.get("usage") or {}
        self.bootstrap = doc.get("bootstrap") or {}

    @classmethod
    def load(cls, path: Path = HERE / "prices.yaml") -> "Prices":
        try:
            return cls(yaml.safe_load(path.read_text()) or {})
        except (OSError, yaml.YAMLError) as exc:
            raise statefiles.ReportError(f"{path}: {exc}") from exc

    def monthly(self, rtype: str, fields: dict) -> float:
        """The fixed monthly price of one object, from the attributes statefiles keeps."""
        if rtype == "aws_dynamodb_table":
            if str(fields.get("billing_mode", "")).upper() != "PROVISIONED":
                return 0.0
            reads = float(fields.get("read_capacity") or 0)
            writes = float(fields.get("write_capacity") or 0)
            return self.hours * (reads * float(self.provisioned.get("read_capacity_unit_hour", 0)) +
                                 writes * float(self.provisioned.get("write_capacity_unit_hour", 0)))
        price = self.fixed.get(rtype)
        if isinstance(price, dict):
            return float((price.get("prices") or {}).get(str(fields.get(price.get("attribute"))), 0))
        return float(price or 0)

    def usage_priced(self, rtype: str, fields: dict) -> bool:
        """An object whose whole price is its use: a usage kind with no fixed price in this form."""
        return rtype in self.usage and self.monthly(rtype, fields) == 0


# --- from state ----------------------------------------------------------------------------------

def lines_from_state(repo: Path, loaded: list[statefiles.Loaded], prices: Prices) -> list[dict]:
    """One line per object with a price or a usage price: owner, service, env, type, name, monthly."""
    lines = []
    for item in loaded:
        stack = item.stack
        owner, _ = statefiles.owner_of(repo, stack.service)
        for res in item.resources:
            monthly = prices.monthly(res.type, res.fields)
            if monthly or prices.usage_priced(res.type, res.fields):
                lines.append({"owner": owner, "service": stack.service, "env": stack.env, "type": res.type,
                              "name": res.name, "monthly": round(monthly, 4), "usage": monthly == 0})
    return lines


def bootstrap_lines(prices: Prices) -> list[dict]:
    owner = str(prices.bootstrap.get("owner") or "team-platform")
    return [{"owner": owner, "service": "bootstrap", "env": "-", "type": o["type"], "name": o["name"],
             "monthly": 0.0, "usage": True} for o in prices.bootstrap.get("objects") or []]


def totals(lines: list[dict], by: str) -> dict[str, dict]:
    found: dict[str, dict] = defaultdict(lambda: {"monthly": 0.0, "fixed_objects": 0, "usage_objects": Counter()})
    for line in lines:
        entry = found[line[by]]
        entry["monthly"] += line["monthly"]
        if line["usage"]:
            entry["usage_objects"][kind_word(line["type"])] += 1
        else:
            entry["fixed_objects"] += 1
    return {k: {"monthly": round(v["monthly"], 2), "fixed_objects": v["fixed_objects"],
                "usage_objects": dict(sorted(v["usage_objects"].items()))} for k, v in sorted(found.items())}


def kind_word(rtype: str) -> str:
    return statefiles.KINDS.get(rtype, (rtype,))[0]


def render_totals(table: dict[str, dict], by: str) -> list[str]:
    rows = [[by, "fixed $/month", "priced objects", "usage-priced objects"]]
    for key, entry in table.items():
        usage = ", ".join(f"{n} {k}" for k, n in entry["usage_objects"].items()) or "-"
        rows.append([key, f"{entry['monthly']:.2f}", entry["fixed_objects"], usage])
    total = sum(e["monthly"] for e in table.values())
    rows.append(["total", f"{total:.2f}", sum(e["fixed_objects"] for e in table.values()), ""])
    return statefiles.columns(rows, indent=0)


# --- from a plan ---------------------------------------------------------------------------------

def plan_delta(doc: dict, prices: Prices) -> dict:
    """What a plan adds to and removes from the fixed monthly cost, and the usage-priced objects it
    creates or destroys. Only the attributes statefiles keeps are read from each change."""
    delta, created, destroyed = 0.0, Counter(), Counter()
    changes = []
    for change in doc.get("resource_changes") or []:
        if change.get("mode", "managed") != "managed":
            continue
        rtype = change.get("type", "")
        body = change.get("change") or {}
        actions = body.get("actions") or []
        before = statefiles.kept(rtype, body.get("before") or {}) if "delete" in actions or "update" in actions else None
        after = statefiles.kept(rtype, body.get("after") or {}) if "create" in actions or "update" in actions else None
        old = prices.monthly(rtype, before) if before is not None else 0.0
        new = prices.monthly(rtype, after) if after is not None else 0.0
        if "create" in actions and "delete" not in actions and prices.usage_priced(rtype, after or {}):
            created[kind_word(rtype)] += 1
        if "delete" in actions and "create" not in actions and prices.usage_priced(rtype, before or {}):
            destroyed[kind_word(rtype)] += 1
        if round(new - old, 4):
            changes.append({"address": change.get("address"), "actions": actions, "monthly_delta": round(new - old, 2)})
        delta += new - old
    return {"monthly_delta": round(delta, 2), "changes": changes, "usage_created": dict(sorted(created.items())),
            "usage_destroyed": dict(sorted(destroyed.items()))}


def render_delta(label: str, d: dict) -> list[str]:
    sign = "+" if d["monthly_delta"] >= 0 else "-"
    lines = [f"{label}: fixed cost {sign}{abs(d['monthly_delta']):.2f} $/month"]
    for change in d["changes"]:
        lines.append(f"  {change['monthly_delta']:+.2f}  {change['address']} ({','.join(change['actions'])})")
    for word, counts in (("creates", d["usage_created"]), ("destroys", d["usage_destroyed"])):
        if counts:
            lines.append(f"  {word} usage-priced: " + ", ".join(f"{n} {k}" for k, n in counts.items()))
    return lines


# --- comparing two reports -------------------------------------------------------------------------------

def compare(old: dict, new: dict) -> list[str]:
    by = new.get("by") or old.get("by") or "owner"
    if old.get("by", by) != by:
        raise statefiles.ReportError(f"the reports are grouped differently ({old.get('by')} and {new.get('by')})")
    a, b = old.get("totals") or {}, new.get("totals") or {}
    rows = [[by, "before", "after", "change"]]
    for key in sorted(set(a) | set(b)):
        x = float((a.get(key) or {}).get("monthly", 0))
        y = float((b.get(key) or {}).get("monthly", 0))
        if round(x, 2) != round(y, 2) or key not in a or key not in b:
            rows.append([key, f"{x:.2f}", f"{y:.2f}", f"{y - x:+.2f}"])
    if len(rows) == 1:
        return [f"no change by {by}"]
    return statefiles.columns(rows, indent=0)


def read_json(path: str) -> dict:
    try:
        return json.loads(Path(path).expanduser().read_text())
    except (OSError, ValueError) as exc:
        raise statefiles.ReportError(f"{path}: {exc}") from exc


def main(argv: list[str] | None = None, repo: Path = statefiles.REPO) -> int:
    parser = argparse.ArgumentParser(prog="costreport", description=__doc__.split("\n\n")[1],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    statefiles.add_arguments(parser)
    parser.add_argument("--by", choices=BY, default="owner", help="group by owner (default), service or env")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--detail", action="store_true", help="list every priced object")
    parser.add_argument("--plan-json", nargs="+", metavar="FILE", help="price planned changes instead of state")
    parser.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"), help="compare two saved --format json reports")
    parser.add_argument("--prices", default=str(HERE / "prices.yaml"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        out = statefiles.report_path(args.out, repo)
        prices = Prices.load(Path(args.prices))
        if args.compare:
            statefiles.emit("\n".join(compare(read_json(args.compare[0]), read_json(args.compare[1]))), out)
            return 0
        if args.plan_json:
            deltas = {path: plan_delta(read_json(path), prices) for path in args.plan_json}
            if args.format == "json":
                text = json.dumps({"plans": deltas}, indent=1, sort_keys=True)
            else:
                text = "\n".join(line for path, d in deltas.items() for line in render_delta(Path(path).name, d))
            statefiles.emit(text, out)
            return 0
        objects, refused = statefiles.group(statefiles.select(repo, args.stack, args.env))
        loaded = statefiles.load(statefiles.source_from(args), objects)
    except statefiles.ReportError as exc:
        print(f"costreport: {exc}", file=sys.stderr)
        return 1
    lines = lines_from_state(repo, loaded, prices)
    if not args.stack and not args.env:
        lines += bootstrap_lines(prices)
    table = totals(lines, args.by)
    if args.format == "json":
        text = json.dumps({"by": args.by, "prices_reviewed": str(prices.doc.get("reviewed")), "totals": table,
                           "objects": lines if args.detail else None,
                           "refused": [{"stack": s.name, "message": m} for s, m in refused]}, indent=1, sort_keys=True)
    else:
        report = render_totals(table, args.by)
        if args.detail:
            report += [""] + statefiles.columns(
                [[ln["owner"], ln["env"], ln["service"], kind_word(ln["type"]), ln["name"],
                  "usage" if ln["usage"] else f"{ln['monthly']:.2f}"] for ln in lines], indent=0)
        report += [f"refused: {s.name}: {m}" for s, m in refused]
        report += [f"no state: {i.obj.key}" for i in loaded if not i.present]
        report.append(f"costreport: list prices reviewed {prices.doc.get('reviewed')}; usage is not estimated")
        text = "\n".join(report)
    statefiles.emit(text, out)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
