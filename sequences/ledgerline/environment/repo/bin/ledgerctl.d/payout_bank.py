"""ledgerctl payout-bank (docs/runbooks/payouts-bank-files.md).

    ledgerctl payout-bank files [--rail R] [--problems]     the files the rails delivered, and what was made of each
    ledgerctl payout-bank show KEY                          what was made of one delivered file
    ledgerctl payout-bank check PATH [--key KEY]            read a file on this workstation as ll-payout-returns would
                                                            (a rail's acknowledgement or returns) or as a rail would
                                                            (our bank.txt or wallet.xml); changes nothing
    ledgerctl payout-bank reprocess KEY                     ask ll-payout-returns to read a delivered file again
    ledgerctl payout-bank simulate ack RUN_ID [--reject REF:CODE ...] [--omit REF ...] [--received-at T]
    ledgerctl payout-bank simulate return REF --reason CODE [--on YYYY-MM-DD]
                                                            development stacks only: deliver what the rail's test
                                                            environment would send

`simulate` exists because a development stack has no rail behind it (services/payout_returns/inbound.py).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

from common import console_cli

def _payouts():
    name = "ledgerctl_plugins._payouts"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_payouts.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def _reports(prefix: str) -> list[dict]:
    from common import aws, settings
    s3 = aws.client("s3")
    out, token = [], None
    while True:
        arguments = {"Bucket": settings.PAYOUT_FILES_BUCKET, "Prefix": prefix}
        if token:
            arguments["ContinuationToken"] = token
        page = s3.list_objects_v2(**arguments)
        for item in page.get("Contents", []):
            body = s3.get_object(Bucket=settings.PAYOUT_FILES_BUCKET, Key=item["Key"])["Body"].read()
            out.append(json.loads(body))
        token = page.get("NextContinuationToken")
        if not token:
            return sorted(out, key=lambda report: report.get("read_at", ""))


def cmd_files(args) -> int:
    _payouts()
    import inbound
    reports = _reports(inbound.REPORT_PREFIX)
    if args.rail:
        reports = [r for r in reports if r.get("rail") == args.rail]
    if args.problems:
        reports = [r for r in reports if r.get("problems")]
    rows = [{"key": r["key"], "kind": r.get("kind"), "rail": r.get("rail"), "lines": r.get("lines"),
             "used": "yes" if r.get("used") else "NO", "read_at": r.get("read_at"),
             "problems": len(r.get("problems") or [])} for r in reports]

    def table(rows):
        console_cli.columns(rows, [("read_at", "read", 21), ("key", "file", 34), ("kind", "kind", 8),
                                   ("rail", "rail", 15), ("lines", "lines", 6), ("used", "used", 5), ("problems", "problems", 0)])
        print(f"{len(rows)} file(s)")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    _payouts()
    import inbound
    from botocore.exceptions import ClientError
    from common import aws, settings
    try:
        body = aws.client("s3").get_object(Bucket=settings.PAYOUT_FILES_BUCKET,
                                           Key=inbound.REPORT_PREFIX + args.key + ".json")["Body"].read()
    except ClientError:
        print(f"no report for {args.key}: the file was not delivered, or not read yet", file=sys.stderr)
        return 1
    console_cli.emit(args, json.loads(body), None)
    return 0


def cmd_check(args) -> int:
    _payouts()
    import inbound
    import rails
    path = Path(args.path)
    text = path.read_text()
    key = args.key or path.name
    if key.endswith(("bank.txt", "wallet.xml")) and not args.key:
        found = inbound.parse_payment_file(key, text)
    else:
        rail = rails.inbound_rail(key)
        found = inbound.parse(key, text, rail, rails.rail(rail)["inbound_prefix"] if rail else None)

    def text_out(found):
        print(f"{found['key']}: {found['kind'] or 'unknown kind'}, rail {found['rail'] or '-'}, {len(found['lines'])} line(s)")
        for name, value in sorted(found["header"].items()):
            print(f"  {name}: {value}")
        for problem in found["problems"]:
            where = f"record {problem['line']}" if problem["line"] else "file"
            print(f"  PROBLEM {where}: {problem['problem']}")
        print("  usable" if found["usable"] else "  NOT usable: ll-payout-returns would use nothing of it")
    console_cli.emit(args, found.as_dict(), text_out)
    return 0 if found.usable else 1


def cmd_reprocess(args) -> int:
    shared = _payouts()
    ok, answer = shared.invoke(shared.RETURNS_FUNCTION, {"action": "reprocess", "key": args.key})
    console_cli.emit(args, answer, None)
    return 0 if ok else 1


def _put(key: str, text: str) -> None:
    import inbound
    from common import aws
    aws.client("s3").put_object(Bucket=inbound.INBOUND_BUCKET, Key=key, Body=text.encode())
    print(f"delivered s3://{inbound.INBOUND_BUCKET}/{key}")


def cmd_simulate_ack(args) -> int:
    _payouts()
    import inbound
    import rails
    import recon
    rejects = {}
    for item in args.reject or []:
        ref, _, code = item.partition(":")
        if not code:
            raise SystemExit(f"--reject {item!r}: expected REF:CODE")
        rejects[ref] = code
    now = dt.datetime.now(dt.timezone.utc)
    if args.received_at:
        from common import timeutil
        try:
            now = timeutil.parse_iso(args.received_at)
        except ValueError:
            raise SystemExit(f"--received-at {args.received_at!r}: expected YYYY-MM-DDTHH:MM:SSZ") from None
    delivered = 0
    for rail in rails.names():
        ours = recon.our_file(args.run_id, rail)
        if ours is None:
            continue
        lines = [dict(line, status="rejected" if line["ref"] in rejects else "accepted", reason=rejects.get(line["ref"]))
                 for line in ours.lines if line["ref"] not in (args.omit or [])]
        prefix = rails.rail(rail)["inbound_prefix"]
        if rail == "bank":
            _put(f"{prefix}acks/{args.run_id}.txt", inbound.bank_ack_text(args.run_id, now, lines))
        else:
            _put(f"{prefix}acks/{args.run_id}.xml", inbound.wallet_ack_text(args.run_id, now, lines))
        delivered += 1
    if not delivered:
        print(f"run {args.run_id} wrote no payment file", file=sys.stderr)
        return 1
    return 0


def cmd_simulate_return(args) -> int:
    _payouts()
    import inbound
    import rails
    import returns
    sent = returns.payment(args.ref)
    if sent is None:
        print(f"{args.ref} is not a payout or a payout sent again", file=sys.stderr)
        return 1
    rail = sent.get("rail") or rails.default_rail()
    on = console_cli.day(args.on)
    line = {"ref": args.ref, "account_id": sent["account_id"], "amount": sent["amount"],
            "currency": sent.get("currency") or returns.currency_of(sent["account_id"], sent["merchant_id"]),
            "reason": args.reason, "returned_on": on.isoformat()}
    prefix = rails.rail(rail)["inbound_prefix"]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%H%M%S")
    if rail == "bank":
        _put(f"{prefix}returns/{on.strftime('%Y%m%d')}-{stamp}.txt", inbound.bank_returns_text(on, f"SIM{stamp}", [line]))
    else:
        _put(f"{prefix}returns/{on.isoformat()}-{stamp}.xml", inbound.wallet_returns_text(on, [line]))
    return 0


def register(sub) -> None:
    group = sub.add_parser("payout-bank", help="files exchanged with the payout rails").add_subparsers(dest="sub", required=True)
    p = group.add_parser("files", help="the files the rails delivered and what was made of each")
    p.add_argument("--rail")
    p.add_argument("--problems", action="store_true", help="only files with problems")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_files, args))
    p = group.add_parser("show", help="what was made of one delivered file")
    p.add_argument("key")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    p = group.add_parser("check", help="read a local file as ll-payout-returns (or a rail) would; changes nothing")
    p.add_argument("path")
    p.add_argument("--key", help="the key it has (or would have) in s3://ll-bank-inbound/, which says its rail and kind")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_check, args))
    p = group.add_parser("reprocess", help="ask ll-payout-returns to read a delivered file again")
    p.add_argument("key")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_reprocess, args))
    simulate = group.add_parser("simulate", help="development stacks only: deliver what a rail's test environment would").add_subparsers(
        dest="what", required=True)
    p = simulate.add_parser("ack", help="acknowledge every line of a run's payment files")
    p.add_argument("run_id")
    p.add_argument("--reject", action="append", metavar="REF:CODE", help="reject this line with this reason code")
    p.add_argument("--omit", action="append", metavar="REF", help="leave this line out of the acknowledgement")
    p.add_argument("--received-at", metavar="YYYY-MM-DDTHH:MM:SSZ", help="when the rail received the file (default: now)")
    p.set_defaults(run=lambda args: console_cli.run(cmd_simulate_ack, args))
    p = simulate.add_parser("return", help="return one payout (or a payout sent again)")
    p.add_argument("ref")
    p.add_argument("--reason", required=True, metavar="CODE")
    p.add_argument("--on", metavar="YYYY-MM-DD", help="the day of the return (default: today)")
    p.set_defaults(run=lambda args: console_cli.run(cmd_simulate_return, args))
