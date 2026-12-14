"""ledgerctl processor-exceptions list|show|aging|investigate|note|resolve|accept|reopen
(docs/runbooks/processor-exceptions.md).

Actions are taken by ll-processor-files, which checks the team against the exception's kind and
keeps every action in the history.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

STATUSES = ("open", "investigating", "resolved", "accepted", "cleared")
ACTIONS = (("note", "add to the history, change nothing"), ("resolve", "the cause is fixed"),
           ("accept", "finance accepts the difference as it is"), ("reopen", "open it again"))


def _shared():
    name = "ledgerctl_plugins._risk"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_risk.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def cmd_list(args) -> int:
    _shared()
    import processor_exceptions
    rows = processor_exceptions.all_exceptions()
    if args.open:
        rows = [r for r in rows if r.get("status") in ("open", "investigating")]
    if args.status:
        rows = [r for r in rows if r.get("status") == args.status]
    if args.kind:
        rows = [r for r in rows if r.get("kind") == args.kind]
    if args.merchant:
        rows = [r for r in rows if r.get("merchant_id") == args.merchant]

    def table(rows):
        console_cli.columns(rows, [("exception_id", "exception", 48), ("merchant_id", "merchant", 18), ("status", "status", 13),
                                   ("opened_on", "opened", 10), ("due_on", "due", 10), ("sightings", "seen", 5),
                                   ("assignee", "assignee", 0)])
        print(f"{len(rows)} exception(s)")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    shared = _shared()
    import processor_exceptions
    row = processor_exceptions.get(args.exception_id)
    if row is None:
        print(f"no exception {args.exception_id}", file=sys.stderr)
        return 1

    def text(row):
        print(f"{row['exception_id']}: {row['status']} ({', '.join(row.get('teams') or [])}); {row['description']}")
        print(f"  opened {row['opened_on']} by {row['first_file']}, due {row['due_on']}, seen {row['sightings']} time(s), "
              f"last in {row['last_file']}" + (f"; assignee {row['assignee']}" if row.get("assignee") else ""))
        facts = dict(row.get("facts") or {})
        currency = facts.get("currency")
        for name in ("amount", "captured", "held", "total_fee", "parts"):
            if facts.get(name) is not None:
                facts[name] = shared.amount(facts[name], currency)
        print("  " + ", ".join(f"{k} {v}" for k, v in sorted(facts.items())))
        shared.history(row.get("history"))
    console_cli.emit(args, row, text)
    return 0


def cmd_aging(args) -> int:
    _shared()
    import processor_exceptions
    day = console_cli.day(args.day).isoformat()
    found = processor_exceptions.aging(day)

    def text(found):
        print(f"as of {found['day']}: {found['open']} open, {found['overdue']} past due")
        for kind, bucket in found["kinds"].items():
            print(f"  {kind:<30} {bucket['open']:>4} open {bucket['overdue']:>4} past due, oldest {bucket['oldest']}")
    console_cli.emit(args, found, text)
    return 0


def cmd_act(args) -> int:
    shared = _shared()
    request = {"action": args.action, "exception_id": args.exception_id, "team": args.operator, "reason": args.reason}
    if getattr(args, "assignee", None):
        request["assignee"] = args.assignee
    ok, answer = shared.invoke(shared.PROCESSOR_FUNCTION, {"exception": request})
    if not ok:
        return shared.refused(shared.PROCESSOR_FUNCTION, answer)
    row = answer["exception"]
    print(f"{row['exception_id']}: {row['status']} ({args.operator})")
    return 0


def register(sub) -> None:
    group = sub.add_parser("processor-exceptions", help="exceptions of the processor's files: list, show, aging, actions"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("list")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--kind")
    p.add_argument("--merchant")
    p.add_argument("--open", action="store_true", help="open or investigating only")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("show")
    p.add_argument("exception_id")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    p = group.add_parser("aging", help="open and investigating ones per kind, past due as of a day")
    p.add_argument("--day", required=True)
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_aging, args))
    p = group.add_parser("investigate", help="a team takes it")
    p.add_argument("exception_id")
    p.add_argument("--assignee", required=True)
    p.add_argument("--reason", required=True)
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_act, _with(args, action="investigate")))
    for action, text in ACTIONS:
        p = group.add_parser(action, help=text)
        p.add_argument("exception_id")
        p.add_argument("--reason", required=True)
        console_cli.add_team(p)
        p.set_defaults(run=lambda args, action=action: console_cli.run(cmd_act, _with(args, action=action)))


def _with(args, **values):
    for name, value in values.items():
        setattr(args, name, value)
    return args
