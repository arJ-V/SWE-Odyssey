"""ledgerctl risk-scores list|run (docs/runbooks/risk-scores.md).

`run` asks ll-risk-rules, so a day scored by hand is scored as the nightly run scores it;
`--preview` keeps nothing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

BANDS = ("low", "elevated", "high")
PARTS = ("card_alerts", "dispute_rate", "refund_rate", "processor_exceptions", "risk_review")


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


def _flat(row: dict) -> dict:
    out = {"merchant_id": row["merchant_id"], "day": row["day"], "score": row["score"], "band": row["band"],
           "previous": row.get("previous_band") or "-"}
    for part in PARTS:
        component = (row.get("components") or {}).get(part) or {}
        out[part] = component.get("points", "")
    rate = (row.get("components") or {}).get("dispute_rate") or {}
    out["disputes"] = f"{rate.get('disputes', 0)}/{rate.get('captures', 0)}" if rate else ""
    return out


def cmd_list(args) -> int:
    _shared()
    import risk_scores
    day = console_cli.day(args.day).isoformat()
    rows = risk_scores.for_day(day)
    if args.band:
        rows = [row for row in rows if row["band"] == args.band]
    flat = [_flat(row) for row in rows]

    def table(rows):
        console_cli.columns(rows, [("merchant_id", "merchant", 18), ("score", "score", 6), ("band", "band", 9),
                                   ("previous", "before", 9), ("card_alerts", "alerts", 7), ("dispute_rate", "disputes", 9),
                                   ("disputes", "of captures", 12), ("refund_rate", "refunds", 8),
                                   ("processor_exceptions", "processor", 10), ("risk_review", "review", 0)])
        bands = {}
        for row in rows:
            bands[row["band"]] = bands.get(row["band"], 0) + 1
        print(f"{len(rows)} merchant(s) scored for {day}: {bands or 'none (run: ledgerctl risk-scores run --day ' + day + ')'}")
    console_cli.emit(args, rows if args.json else flat, table)
    return 0


def cmd_run(args) -> int:
    shared = _shared()
    day = console_cli.day(args.day).isoformat()
    request = {"day": day, "keep": not args.preview}
    if args.merchant:
        request["merchants"] = args.merchant
    ok, answer = shared.invoke(shared.RISK_FUNCTION, {"scores": request})
    if not ok:
        return shared.refused(shared.RISK_FUNCTION, answer)

    def text(answer):
        kept = "previewed" if args.preview else "kept"
        print(f"{answer['scored']} merchant(s) scored for {answer['day']} ({kept}; lookback {answer['lookback'][0]} to "
              f"{answer['lookback'][1]}): {answer['bands']}")
        if answer.get("band_changed"):
            print(f"  band changed: {', '.join(answer['band_changed'])}")
        for row in answer["rows"]:
            if row["band"] != "low":
                print(f"  {row['merchant_id']:<20} {row['score']:>3} {row['band']}")
    console_cli.emit(args, answer, text)
    return 0


def register(sub) -> None:
    group = sub.add_parser("risk-scores", help="merchant risk scores: list, run").add_subparsers(dest="sub", required=True)
    p = group.add_parser("list", help="every merchant's score of a day, highest first")
    p.add_argument("--day", help="YYYY-MM-DD (default: today, UTC)")
    p.add_argument("--band", choices=BANDS)
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("run", help="score a day now")
    p.add_argument("--day", required=True)
    p.add_argument("--merchant", action="append")
    p.add_argument("--preview", action="store_true", help="compute and print, keep nothing")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_run, args))
