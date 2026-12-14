"""ledgerctl kyc: merchants' KYC reviews as the console records them (docs/runbooks/console-kyc.md).

    ledgerctl kyc show MERCHANT
    ledgerctl kyc request MERCHANT [--note N] --as onboarding|risk
    ledgerctl kyc submitted MERCHANT --document KIND:RECEIVED[:EXPIRES] ... --as onboarding|support
    ledgerctl kyc review MERCHANT --as risk
    ledgerctl kyc verify MERCHANT [--note N] --as risk
    ledgerctl kyc reject MERCHANT --note N --as risk
    ledgerctl kyc due [--within DAYS] [--as-of DATE]                  the re-verification queue
    ledgerctl kyc summary [--as-of DATE]                              merchants per state
"""

from __future__ import annotations

import json

from common import console_cli

MOVES = {"request": "requested", "submitted": "submitted", "review": "in_review", "verify": "verified",
         "reject": "rejected"}


def document(text: str) -> dict:
    """KIND:RECEIVED[:EXPIRES] -> {"kind", "received_on", "expires_on"?}"""
    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise SystemExit(f"--document {text!r}: KIND:RECEIVED[:EXPIRES], dates as YYYY-MM-DD")
    out = {"kind": parts[0], "received_on": parts[1]}
    if len(parts) == 3:
        out["expires_on"] = parts[2]
    return out


def cmd_show(args) -> int:
    from common import console_kyc, merchants
    merchant = merchants.get(args.merchant)
    if merchant is None:
        raise SystemExit(f"no merchant {args.merchant}")
    today = console_cli.day(None)
    kyc = merchant.get("kyc") or {}
    out = {"merchant_id": merchant["merchant_id"], "channel": merchant.get("channel"),
           "state": console_kyc.effective_state(merchant, today), "expires_on": kyc.get("expires_on"),
           "documents": kyc.get("documents") or [], "history": kyc.get("history") or [],
           "required": list(console_kyc.REQUIRED_DOCUMENTS.get(merchant.get("channel"), ())),
           "blocks": console_kyc.blocks(merchant, today)}

    def table(out):
        print(f"{out['merchant_id']} ({out['channel']}): KYC {out['state']}"
              + (f", expires {out['expires_on']}" if out["expires_on"] else ""))
        if out["blocks"]:
            print(f"  blocks reinstatement and new accounts: {out['blocks']}")
        for d in out["documents"]:
            print(f"  document {d['kind']:<22} received {d.get('received_on', '')} expires {d.get('expires_on', '-')}")
        for step in out["history"]:
            print(f"  {step['at']}  {step['by']:<11} {step.get('from') or '-':>10} -> {step['to']:<10} {step.get('note', '')}")
    console_cli.emit(args, out, table)
    return 0


def cmd_move(args) -> int:
    body = {"merchant_id": args.merchant, "to": MOVES[args.sub]}
    if getattr(args, "note", None):
        body["note"] = args.note
    if getattr(args, "document", None):
        body["documents"] = [document(text) for text in args.document]
    print(json.dumps(console_cli.job("kyc.move", body, args.operator), indent=1, sort_keys=True))
    return 0


def cmd_due(args) -> int:
    from common import console_kyc, merchants
    rows = console_kyc.due(merchants.all_merchants(), console_cli.day(args.as_of), args.within)

    def table(rows):
        console_cli.columns(rows, [("merchant_id", "merchant", 20), ("name", "name", 28), ("expires_on", "expires", 11),
                                   ("days_left", "days left", 9), ("state", "state", 0)])
        print(f"{len(rows)} review(s) due within {args.within} days")
    console_cli.emit(args, rows, table)
    return 0


def cmd_summary(args) -> int:
    from common import console_kyc, merchants
    counts = console_kyc.summary(merchants.all_merchants(), console_cli.day(args.as_of))

    def table(counts):
        for state, count in counts.items():
            print(f"{state:<12} {count:>5}")
    console_cli.emit(args, counts, table)
    return 0


def register(sub) -> None:
    group = sub.add_parser("kyc", help="merchants' KYC reviews: show, move, due, summary (console)"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("show", help="where a merchant's review is, with documents and history")
    p.add_argument("merchant")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    for name, helptext in (("request", "ask the merchant for documents"),
                           ("submitted", "record the documents the merchant sent"),
                           ("review", "risk starts the review"), ("verify", "risk accepts the documents"),
                           ("reject", "risk does not accept them (say why)")):
        p = group.add_parser(name, help=helptext)
        p.add_argument("merchant")
        p.add_argument("--note", required=(name == "reject"))
        if name == "submitted":
            p.add_argument("--document", action="append", required=True, metavar="KIND:RECEIVED[:EXPIRES]")
        console_cli.add_team(p)
        p.set_defaults(run=lambda args: console_cli.run(cmd_move, args))
    p = group.add_parser("due", help="reviews that expire soon or have expired")
    p.add_argument("--within", type=int, default=60, metavar="DAYS")
    p.add_argument("--as-of", metavar="YYYY-MM-DD")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_due, args))
    p = group.add_parser("summary", help="how many merchants are in each review state")
    p.add_argument("--as-of", metavar="YYYY-MM-DD")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_summary, args))
