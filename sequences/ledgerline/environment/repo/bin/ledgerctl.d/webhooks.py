"""ledgerctl webhooks (docs/api-webhooks.md, "Operating webhooks").

    ledgerctl webhooks topics                                   the topics and what each carries
    ledgerctl webhooks check                                    the topics contract against the event catalog
    ledgerctl webhooks endpoints [--merchant M]                 endpoints, by merchant
    ledgerctl webhooks show ENDPOINT                            one endpoint, its history, its deliveries by state
    ledgerctl webhooks register --merchant M (--url URL | --pull) [--topics T,..] [--description D] --as TEAM
    ledgerctl webhooks disable ENDPOINT --reason TEXT --as TEAM
    ledgerctl webhooks enable ENDPOINT --as TEAM
    ledgerctl webhooks rotate ENDPOINT --as TEAM                a new secret; the old one signs for the overlap
    ledgerctl webhooks reveal ENDPOINT --as TEAM                the current secret (kept in the history)
    ledgerctl webhooks deliveries ENDPOINT [--state S] [--since DATE]
    ledgerctl webhooks redeliver DELIVERY_ID --as TEAM          send a failed delivery again
    ledgerctl webhooks pull ENDPOINT [--secret S] [--ack]       a pull endpoint's waiting deliveries, verified

Reads use ll-webhooks' modules; changes invoke ll-webhooks, which checks the team (`managed_by`).
Only register, rotate and reveal print a secret. `pull` verifies with the client library (secret from
--secret or LEDGERLINE_WEBHOOK_SECRET) and acknowledges only what verified (--ack).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

from common import console_cli


def _shared():
    name = "ledgerctl_plugins._webhooks"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_webhooks.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def _act(payload: dict) -> int:
    shared = _shared()
    ok, answer = shared.invoke(payload)
    if not ok:
        return shared.refused(answer)
    print(json.dumps(answer, indent=1, sort_keys=True, default=str))
    return 0


# --- reading --------------------------------------------------------------------------------------------

def cmd_topics(args) -> int:
    _shared()
    import webhook_topics
    rows = webhook_topics.describe()
    for row in rows:
        row["made_from"] = row["event"] or "on request"
        if row["when"]:
            row["made_from"] += " " + ",".join(f"{k}={v}" for k, v in sorted(row["when"].items()))

    def table(rows):
        console_cli.columns(rows, [("topic", "topic", 22), ("made_from", "made from", 26), ("fields", "fields", 0)])
    console_cli.emit(args, rows, table)
    return 0


def cmd_check(args) -> int:
    _shared()
    import webhook_topics
    problems = webhook_topics.problems()
    if getattr(args, "json", False):
        print(json.dumps({"problems": problems}, indent=1))
    else:
        for problem in problems:
            print(f"FAIL webhooks  contracts/webhooks/topics.yaml: {problem}")
        print(f"{len(webhook_topics.topics())} topic(s), {len(problems)} problem(s)")
    return 1 if problems else 0


def cmd_endpoints(args) -> int:
    _shared()
    import webhook_endpoints
    rows = webhook_endpoints.for_merchant(args.merchant) if args.merchant else webhook_endpoints.all_endpoints()
    rows = [webhook_endpoints.shown(row) for row in rows]
    for row in rows:
        row["where"] = row.get("url") or "(pull)"

    def table(rows):
        console_cli.columns(rows, [("endpoint_id", "endpoint", 20), ("merchant_id", "merchant", 18), ("status", "status", 9),
                                   ("consecutive_failures", "fails", 6), ("topics", "topics", 44), ("where", "url", 0)])
        print(f"{len(rows)} endpoint(s)")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    _shared()
    import webhook_deliveries
    import webhook_endpoints
    row = webhook_endpoints.get(args.endpoint)
    if row is None:
        print(f"no endpoint {args.endpoint}", file=sys.stderr)
        return 1
    states: dict[str, int] = {}
    for delivery in webhook_deliveries.for_endpoint(args.endpoint):
        states[delivery.get("state", "?")] = states.get(delivery.get("state", "?"), 0) + 1
    detail = {"endpoint": webhook_endpoints.shown(row), "history": row.get("history") or [], "deliveries": states}
    print(json.dumps(detail, indent=1, sort_keys=True, default=str))
    return 0


def cmd_deliveries(args) -> int:
    _shared()
    import webhook_deliveries
    since = console_cli.day(args.since).isoformat() if args.since else None
    rows = [webhook_deliveries.shown(row) for row in webhook_deliveries.for_endpoint(args.endpoint, since=since, state=args.state)]
    for row in rows:
        row["last"] = row.get("last_status") or row.get("last_error") or ""
        row["missing_fields"] = ",".join(row.get("missing") or [])

    def table(rows):
        console_cli.columns(rows, [("delivery_id", "delivery", 50), ("topic", "topic", 22), ("state", "state", 11),
                                   ("attempts", "tries", 6), ("last", "last", 8), ("created_at", "created", 21),
                                   ("missing_fields", "missing", 0)])
        print(f"{len(rows)} delivery(ies)")
    console_cli.emit(args, rows, table)
    return 0


# --- changing ---------------------------------------------------------------------------------------------

def cmd_register(args) -> int:
    shared = _shared()
    if bool(args.url) == bool(args.pull):
        print("give --url for an https endpoint or --pull for a pull endpoint", file=sys.stderr)
        return 2
    return _act({"action": "register", "operator": args.operator, "merchant_id": args.merchant,
                 "kind": "pull" if args.pull else "https", "url": args.url or "", "topics": shared.topics_arg(args.topics),
                 "description": args.description or ""})


def cmd_simple(action: str):
    def run(args) -> int:
        payload = {"action": action, "operator": args.operator}
        if hasattr(args, "endpoint"):
            payload["endpoint_id"] = args.endpoint
        if hasattr(args, "delivery"):
            payload["delivery_id"] = args.delivery
        if getattr(args, "reason", None):
            payload["reason"] = args.reason
        return _act(payload)
    return run


def cmd_pull(args) -> int:
    shared = _shared()
    from ledgerline_client import webhooks as verifier
    secret = args.secret or os.environ.get("LEDGERLINE_WEBHOOK_SECRET", "")
    if not secret:
        print("give the endpoint's secret (--secret or LEDGERLINE_WEBHOOK_SECRET) to verify what is pulled", file=sys.stderr)
        return 2
    ok, answer = shared.invoke({"action": "pull", "endpoint_id": args.endpoint, "limit": args.limit})
    if not ok:
        return shared.refused(answer)
    verified, rows = [], []
    for item in answer.get("deliveries") or []:
        try:
            event = verifier.verify(item["body"].encode(), item["signature"], [secret])
            rows.append({"delivery_id": item["delivery_id"], "verified": True, "event": event})
            verified.append(item["delivery_id"])
        except verifier.SignatureError as refused:
            rows.append({"delivery_id": item["delivery_id"], "verified": False, "reason": refused.reason})
    out = {"endpoint_id": args.endpoint, "deliveries": rows}
    if args.ack and verified:
        ok, acked = shared.invoke({"action": "ack", "endpoint_id": args.endpoint, "deliveries": verified})
        if not ok:
            return shared.refused(acked)
        out["acknowledged"] = acked
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if all(row["verified"] for row in rows) else 1


def register(sub) -> None:
    p = sub.add_parser("webhooks", help="merchants' webhook endpoints and deliveries")
    commands = p.add_subparsers(dest="webhooks_command", required=True)

    c = commands.add_parser("topics", help="the topics and what each carries")
    console_cli.add_json(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_topics, args))

    c = commands.add_parser("check", help="contracts/webhooks/topics.yaml against the event catalog")
    console_cli.add_json(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_check, args))

    c = commands.add_parser("endpoints", help="registered endpoints")
    c.add_argument("--merchant")
    console_cli.add_json(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_endpoints, args))

    c = commands.add_parser("show", help="one endpoint, its history and its deliveries by state")
    c.add_argument("endpoint")
    c.set_defaults(run=lambda args: console_cli.run(cmd_show, args))

    c = commands.add_parser("register", help="register an endpoint for a merchant")
    c.add_argument("--merchant", required=True)
    c.add_argument("--url")
    c.add_argument("--pull", action="store_true", help="a pull endpoint (no URL)")
    c.add_argument("--topics", help="comma-separated (default: every topic)")
    c.add_argument("--description")
    console_cli.add_team(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_register, args))

    for name, text in (("disable", "stop sending to an endpoint"), ("enable", "send to it again"),
                       ("rotate", "a new secret"), ("reveal", "print the current secret")):
        c = commands.add_parser(name, help=text)
        c.add_argument("endpoint")
        if name == "disable":
            c.add_argument("--reason", required=True)
        console_cli.add_team(c)
        c.set_defaults(run=lambda args, action=name: console_cli.run(cmd_simple(action), args))

    c = commands.add_parser("deliveries", help="an endpoint's deliveries, oldest first")
    c.add_argument("endpoint")
    c.add_argument("--state", choices=("pending", "retrying", "waiting", "delivered", "failed", "incomplete"))
    c.add_argument("--since", help="created on or after this day (YYYY-MM-DD)")
    console_cli.add_json(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_deliveries, args))

    c = commands.add_parser("redeliver", help="send a failed delivery again")
    c.add_argument("delivery")
    console_cli.add_team(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_simple("redeliver"), args))

    c = commands.add_parser("pull", help="a pull endpoint's waiting deliveries, verified with the client library")
    c.add_argument("endpoint")
    c.add_argument("--secret", help="the endpoint's secret (default: LEDGERLINE_WEBHOOK_SECRET)")
    c.add_argument("--limit", type=int, default=25)
    c.add_argument("--ack", action="store_true", help="acknowledge the deliveries that verified")
    c.set_defaults(run=lambda args: console_cli.run(cmd_pull, args))
