"""ledgerctl risk-alerts list|show|ack|dismiss|reopen|escalate (docs/runbooks/risk-rules.md).

Decisions are made by ll-risk-rules, which checks the team and keeps them in the alert's history.
`escalate` places the payout hold through the console first (audited like any hold) and records it
on the alert second; if the second step is refused, the hold stands and the refusal says so.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

STATUSES = ("open", "acknowledged", "dismissed", "escalated")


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


def _public(row: dict) -> dict:
    """An alert as the views show it: the card masked, its key left out."""
    shown = dict(row)
    shown.pop("subject", None)
    return shown


def cmd_list(args) -> int:
    shared = _shared()
    import risk_alerts
    rows = risk_alerts.all_alerts()
    if args.status:
        rows = [r for r in rows if r.get("status") == args.status]
    if args.rule:
        rows = [r for r in rows if r["rule"] == args.rule]
    if args.merchant:
        rows = [r for r in rows if args.merchant in (r.get("merchants") or [])]
    if args.since:
        rows = [r for r in rows if r.get("window", "") >= args.since]
    shown = [_public(r) for r in rows]
    for row in shown:
        row["shown_amount"] = shared.amount(row.get("amount"))
        row["merchant_count"] = len(row.get("merchants") or [])

    def table(rows):
        console_cli.columns(rows, [("rule", "rule", 18), ("severity", "severity", 8), ("shown", "payer", 16),
                                   ("window", "hour", 14), ("payments", "payments", 9), ("merchant_count", "merchants", 10),
                                   ("shown_amount", "amount", 12), ("status", "status", 13), ("hold_id", "hold", 0)])
        print(f"{len(rows)} alert(s); {risk_alerts.summary(rows)}")
    console_cli.emit(args, shown, table)
    return 0


def cmd_show(args) -> int:
    shared = _shared()
    import risk_alerts
    import risk_windows
    row = risk_alerts.get(args.alert_id)
    if row is None:
        print(f"no alert {args.alert_id}", file=sys.stderr)
        return 1
    windows = [{"window": w["window"], "payments": w.get("payments"), "amount": w.get("amount"),
                "merchants": sorted(set(w.get("merchants") or []))}
               for w in risk_windows.subject_windows(row["subject"]) if w["window"] in (row.get("windows") or [])]
    detail = {"alert": _public(row), "windows": windows}

    def text(detail):
        a = detail["alert"]
        print(f"{a['alert_id']}  {a['shown']}  {a['severity']}  {a['status']}")
        print(f"  {a['description']} ({a['scope']} scope at {a['window']})")
        print(f"  met: {'; '.join(a.get('met') or [])}")
        print(f"  {a['payments']} payment(s), {shared.amount(a.get('amount'))}, merchants: "
              + ", ".join(f"{m} ({n})" for m, n in (a.get("merchant_payments") or {}).items()))
        if a.get("hold_id"):
            print(f"  escalated: hold {a['hold_id']} on {a.get('escalated_merchant')}" + (f", case {a['case']}" if a.get("case") else ""))
        for w in detail["windows"]:
            print(f"  window {w['window']}: {w['payments']} payment(s), {shared.amount(w['amount'])}, {', '.join(w['merchants'])}")
        shared.history(a.get("history"))
    console_cli.emit(args, detail, text)
    return 0


def _decide(args, extra: dict | None = None) -> dict | None:
    shared = _shared()
    request = {"action": args.decision, "alert_id": args.alert_id, "team": args.operator, "reason": args.reason}
    request.update(extra or {})
    ok, answer = shared.invoke(shared.RISK_FUNCTION, {"alert": request})
    if not ok:
        shared.refused(shared.RISK_FUNCTION, answer)
        return None
    return answer["alert"]


def cmd_decide(args) -> int:
    row = _decide(args)
    if row is None:
        return 1
    print(f"{row['rule']} at {row['window']}: {row['status']} ({args.operator})")
    return 0


def cmd_escalate(args) -> int:
    _shared()
    import risk_alerts
    alert_id = args.alert_id
    row = risk_alerts.get(alert_id)
    if row is None:
        print(f"no alert {alert_id}", file=sys.stderr)
        return 1
    if row.get("status") not in ("open", "acknowledged"):
        print(f"an alert that is {row.get('status')} cannot be escalated", file=sys.stderr)
        return 1
    if args.merchant not in (row.get("merchants") or []):
        print(f"{args.merchant} is not a merchant this alert names ({', '.join(row.get('merchants') or [])})", file=sys.stderr)
        return 1
    hold = console_cli.api("POST", "/holds", {"merchant_id": args.merchant, "case": args.case,
                                              "reason": f"{args.reason} (risk alert {row['rule']} at {row['window']})"},
                           args.operator)
    hold_id = (hold.get("hold") or hold).get("hold_id")
    print(f"hold {hold_id} placed on {args.merchant} ({args.operator}, case {args.case})")
    decided = _decide(args, {"hold_id": hold_id, "merchant_id": args.merchant, "case": args.case})
    if decided is None:
        print(f"the hold {hold_id} stands; the alert was not marked escalated", file=sys.stderr)
        return 1
    print(f"{decided['rule']} at {decided['window']}: escalated")
    return 0


def register(sub) -> None:
    group = sub.add_parser("risk-alerts", help="alerts of the risk rules: list, show, ack, dismiss, reopen, escalate"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("list", help="alerts, oldest hour first")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--rule")
    p.add_argument("--merchant")
    p.add_argument("--since", metavar="HOUR")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("show", help="one alert with its windows and history")
    p.add_argument("alert_id")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    for decision, text in (("ack", "risk is looking at it"), ("dismiss", "nothing to do (the reason says why)"),
                           ("reopen", "a dismissed alert is open again")):
        p = group.add_parser(decision, help=text)
        p.add_argument("alert_id")
        p.add_argument("--reason", required=True)
        console_cli.add_team(p)
        p.set_defaults(run=lambda args, decision=decision: console_cli.run(cmd_decide, _with(args, decision=decision)))
    p = group.add_parser("escalate", help="place a payout hold on a merchant the alert names, and record it")
    p.add_argument("alert_id")
    p.add_argument("--merchant", required=True)
    p.add_argument("--case", required=True, help="risk's review id")
    p.add_argument("--reason", required=True)
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_escalate, _with(args, decision="escalate")))


def _with(args, **values):
    for name, value in values.items():
        setattr(args, name, value)
    return args
