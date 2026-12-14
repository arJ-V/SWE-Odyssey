"""planectl waivers expiring: the standing waivers, by how soon they lapse, and whether they still match.

A waiver (waivers/<env>/<service>.yaml, docs/runbooks/waivers.md) lets exactly the addresses and action
list it names through the no-destroy gate of a protected environment. It lives only as long as its
cause. A waiver may say when that is expected to be over:

    - id: W-0123
      ...
      expires: 2027-01-31        # optional; a date (YYYY-MM-DD)

The gate itself does not read `expires`: an expired waiver still matches, which is why this report
exists. Every waiver is listed with one of

    expired             its date has passed: renew it in a change review or retire its cause
    expiring            its date is within --within days (default 30)
    current             its date is later
    no expiry date      it stands until someone retires it
    unreadable date     `expires` is not a date

and, with --plan-json-dir DIR (the directory `planectl plan --all --json-out-dir DIR` wrote), whether
the stack's current plan still has the change it waives: `in use` (every address planned with exactly
the waived actions), `partly in use`, or `unused` (nothing it covers is planned any more: its cause may
be gone). Without plans nothing is said about use. Exit code: 1 when a waiver has expired, else 0.
Nothing here reads the account.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import sys
from pathlib import Path

from planectl import plans
from planectl import stacks as stacks_mod
from planectl.commands import common

WORD = "waivers"
DEFAULT_WITHIN = 30


def register(sub) -> None:
    p = sub.add_parser("waivers", help="waivers: waivers expiring lists them by expiry date and use")
    wsub = p.add_subparsers(dest="waivers_command", required=True, metavar="expiring")
    pp = wsub.add_parser("expiring", help="standing waivers by expiry date, and whether the current plans use them",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pp.add_argument("--within", type=int, default=DEFAULT_WITHIN, metavar="DAYS",
                    help=f"what counts as expiring soon (default {DEFAULT_WITHIN} days)")
    pp.add_argument("--today", metavar="YYYY-MM-DD", help="the date to judge by (default: today, UTC)")
    pp.add_argument("--plan-json-dir", metavar="DIR", help="saved plans (planectl plan --all --json-out-dir DIR)")
    pp.add_argument("--json", action="store_true", help="print the report as JSON")
    pp.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    pp.set_defaults(run=common.entry(run))


@dataclasses.dataclass
class Waiver:
    id: str
    file: str
    stack: str
    addresses: list[str]
    actions: list[str]
    reason: str
    approved_by: str
    expires: str | None
    status: str = ""
    days_left: int | None = None
    use: str | None = None
    matched: list[str] = dataclasses.field(default_factory=list)


def parse_date(value) -> datetime.date | None:
    """A YAML date (PyYAML reads 2027-01-31 as a date already) or a YYYY-MM-DD string."""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def load(repo: Path) -> list[Waiver]:
    """Every waiver in waivers/<env>/<service>.yaml, in file order. A file the gate would refuse is
    skipped here: `planectl verify` reports it (H3-no-destroy)."""
    found = []
    root = repo / "waivers"
    for path in sorted(root.glob("*/*.yaml")) if root.is_dir() else []:
        try:
            doc = stacks_mod.load_yaml(path) or {}
        except stacks_mod.StackError:
            continue
        entries = doc.get("waivers") if isinstance(doc, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            expires = entry.get("expires")
            found.append(Waiver(
                id=str(entry.get("id")), file=path.relative_to(repo).as_posix(), stack=f"{path.parent.name}/{path.stem}",
                addresses=[str(a) for a in entry.get("addresses") or []] if isinstance(entry.get("addresses"), list) else [],
                actions=[str(a) for a in entry.get("actions") or []] if isinstance(entry.get("actions"), list) else [],
                reason=str(entry.get("reason") or ""), approved_by=str(entry.get("approved_by") or ""),
                expires=None if expires is None else str(expires)))
    return found


def judge(waiver: Waiver, today: datetime.date, within: int) -> None:
    if waiver.expires is None:
        waiver.status = "no expiry date"
        return
    date = parse_date(waiver.expires)
    if date is None:
        waiver.status = "unreadable date"
        return
    waiver.days_left = (date - today).days
    if waiver.days_left < 0:
        waiver.status = "expired"
    elif waiver.days_left <= within:
        waiver.status = "expiring"
    else:
        waiver.status = "current"


def planned_actions(plan: dict) -> dict[str, list[str]]:
    return {rc["address"]: list(rc["change"]["actions"]) for rc in plans.resource_changes(plan)
            if rc.get("mode", "managed") == "managed"}


def judge_use(waiver: Waiver, plan: dict | None) -> None:
    if plan is None:
        waiver.use = "no plan"
        return
    actions = planned_actions(plan)
    waiver.matched = [a for a in waiver.addresses if actions.get(a) == waiver.actions]
    if not waiver.addresses or not waiver.matched:
        waiver.use = "unused"
    elif len(waiver.matched) == len(waiver.addresses):
        waiver.use = "in use"
    else:
        waiver.use = "partly in use"


def load_plan(directory: Path, stack: str) -> dict | None:
    path = directory / (stack.replace("/", "-") + ".json")
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except ValueError as exc:
        raise common.CommandError(f"planectl waivers expiring: {path} is not plan JSON ({exc})")


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "waivers expiring")
    if args.within < 0:
        raise common.CommandError("planectl waivers expiring: --within takes a number of days, 0 or more")
    today = datetime.datetime.now(datetime.timezone.utc).date()
    if args.today:
        today = parse_date(args.today)
        if today is None:
            raise common.CommandError(f"planectl waivers expiring: --today {args.today} is not a date (YYYY-MM-DD)")
    plan_dir = Path(args.plan_json_dir) if args.plan_json_dir else None
    if plan_dir is not None and not plan_dir.is_dir():
        raise common.CommandError(f"planectl waivers expiring: {plan_dir} is not a directory")
    waivers = load(repo)
    for waiver in waivers:
        judge(waiver, today, args.within)
        if plan_dir is not None:
            judge_use(waiver, load_plan(plan_dir, waiver.stack))
    order = {"expired": 0, "unreadable date": 1, "expiring": 2, "current": 3, "no expiry date": 4}
    waivers.sort(key=lambda w: (order.get(w.status, 9), w.days_left if w.days_left is not None else 0, w.id))
    doc = {"today": today.isoformat(), "within_days": args.within, "waivers": [dataclasses.asdict(w) for w in waivers]}
    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True))
    else:
        rows = []
        for w in waivers:
            when = w.status
            if w.status in ("expired", "expiring", "current"):
                when = (f"expired {w.expires} ({-w.days_left} day(s) ago)" if w.status == "expired"
                        else f"{w.status} {w.expires} (in {w.days_left} day(s))")
            elif w.status == "unreadable date":
                when = f"unreadable date: expires {w.expires!r}"
            use = ""
            if w.use is not None:
                use = w.use if w.use in ("no plan", "unused") else f"{w.use}: {len(w.matched)} of {len(w.addresses)}"
            rows.append([w.id, w.stack, f"{len(w.addresses)} address(es)", plans.actions_text(w.actions) or "-",
                         when] + ([use] if plan_dir is not None else []))
        for line in common.table(rows, indent=0):
            common.say(line)
    common.write_report(out, doc)
    tally = {s: sum(w.status == s for w in waivers) for s in order}
    common.say(f"waivers expiring: {len(waivers)} waiver(s): {tally['expired']} expired, {tally['expiring']} expiring "
               f"within {args.within} day(s), {tally['no expiry date']} without an expiry date"
               + (f", {tally['unreadable date']} with an unreadable date" if tally["unreadable date"] else "")
               + (f"; {sum(w.use == 'unused' for w in waivers)} unused by the current plans" if plan_dir is not None else ""),
               sys.stderr)
    return 1 if tally["expired"] else 0
