"""ledgerctl processor-files list|show|reprocess|fee-lines (docs/runbooks/processor-files.md).

Reading commands read the tables as ll-processor-files kept them; amounts are added up per currency,
never across currencies. `reprocess` asks ll-processor-files to read a stored file again.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

KINDS = ("settlement", "fees", "disputes")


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
    import processor_store
    rows = processor_store.all_files()
    if args.kind:
        rows = [r for r in rows if r.get("kind") == args.kind]
    if args.since:
        rows = [r for r in rows if r.get("day", "") >= args.since]
    for row in rows:
        row["count_text"] = ", ".join(f"{k} {v}" for k, v in sorted((row.get("counts") or {}).items()) if v)
        row["resent"] = len(row.get("replaced") or [])

    def table(rows):
        console_cli.columns(rows, [("file", "file", 26), ("kind", "kind", 10), ("status", "status", 10), ("rows", "rows", 5),
                                   ("problem_count", "problems", 9), ("resent", "resent", 7), ("processed_at", "processed", 21),
                                   ("count_text", "counts", 0)])
        print(f"{len(rows)} file(s)")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    shared = _shared()
    import processor_store
    row = processor_store.get(args.key)
    if row is None:
        print(f"ll-processor-files has not read {args.key}", file=sys.stderr)
        return 1

    def text(row):
        print(f"{row['file']} ({row['kind']} of {row['day']}): {row['status']}, {row['rows']} row(s), read {row['times']} time(s), "
              f"last at {row['processed_at']}")
        if row.get("detail"):
            print(f"  {row['detail']}")
        print(f"  counts: {row.get('counts')}")
        for problem in row.get("problems") or []:
            print(f"  line {problem.get('line')}: {problem.get('problem')} {problem.get('ref', '')}".rstrip())
        names = {"fees": ("charges", "our_fee", "processor_fee", "margin", "below_cost"),
                 "disputes": ("disputes", "open", "disputed", "held")}.get(row["kind"])
        if names and row.get("summary"):
            for currency, values in shared.by_currency(row["summary"], names).items():
                print(f"  {currency}: " + ", ".join(
                    f"{n} {shared.amount(values[n], currency) if n not in ('charges', 'below_cost', 'disputes', 'open') else values[n]}"
                    for n in names))
        for old in row.get("replaced") or []:
            print(f"  replaced an earlier body {old['digest'][:12]} read at {old.get('processed_at')}")
    console_cli.emit(args, row, text)
    return 0


def cmd_reprocess(args) -> int:
    shared = _shared()
    ok, answer = shared.invoke(shared.PROCESSOR_FUNCTION, {"reprocess": args.key})
    if not ok:
        return shared.refused(shared.PROCESSOR_FUNCTION, answer)
    console_cli.emit(args, answer, lambda a: print(f"{a['file']}: {a['rows']} row(s), {a['counts']}; exceptions {a['exceptions']}"))
    return 0


def cmd_fee_lines(args) -> int:
    shared = _shared()
    import processor_fees
    rows = processor_fees.lines(args.day, args.merchant, args.status)
    for row in rows:
        for name in ("total_fee", "our_fee", "margin"):
            row[f"shown_{name}"] = shared.amount(row.get(name), row.get("currency"))

    def table(rows):
        console_cli.columns(rows, [("day", "day", 10), ("charge_id", "charge", 26), ("merchant_id", "merchant", 18),
                                   ("status", "status", 16), ("shown_our_fee", "our fee", 12),
                                   ("shown_total_fee", "processor", 12), ("shown_margin", "margin", 0)])
        print(f"{len(rows)} line(s)")
    console_cli.emit(args, rows, table)
    return 0


def register(sub) -> None:
    group = sub.add_parser("processor-files", help="the processor's daily files: list, show, reprocess, fee-lines"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("list", help="the files ll-processor-files has read")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--since", metavar="DAY")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("show", help="one file: counts, problems, summary")
    p.add_argument("key", help="reports/<day>.csv, fees/<day>.csv or disputes/<day>.csv")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    p = group.add_parser("reprocess", help="read a stored file again")
    p.add_argument("key")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_reprocess, args))
    p = group.add_parser("fee-lines", help="the fee reports' lines as checked")
    p.add_argument("--day")
    p.add_argument("--merchant")
    p.add_argument("--status", choices=("matched", "charge_missing", "currency_differs", "lines_differ"))
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_fee_lines, args))
