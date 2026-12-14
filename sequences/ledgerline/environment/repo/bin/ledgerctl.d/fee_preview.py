"""ledgerctl fee-preview: the fee a merchant's terms charge, now and under proposed pricing
(docs/runbooks/console-reports.md, "Fee preview").

    ledgerctl fee-preview --merchant M [--amount 12.50 ...] [--minor 1250 ...] [--account ACCOUNT]
    ledgerctl fee-preview --merchant M --set fee_bps=120 [--set fee_cap=2000 ...] [--amount ...]
    ledgerctl fee-preview --merchant M --set fee_bps=120 --account ACCOUNT --since DATE [--until DATE]

Without --set: the fee, the net and the entries of a capture of each amount under the merchant's
terms now. With --set: each amount under the terms now and under the proposed pricing; with
--account and --since also what the account's captures in that period were charged and would
have been charged. Nothing is changed: `ledgerctl terms set` changes pricing.
"""

from __future__ import annotations

from common import console_cli


def _changes(assignments: list[str]) -> dict:
    out = {}
    for assignment in assignments or []:
        name, _, value = assignment.partition("=")
        if not value:
            raise SystemExit(f"--set {assignment!r}: FIELD=VALUE (VALUE a whole number, or null)")
        try:
            out[name.strip()] = None if value.strip() == "null" else int(value)
        except ValueError:
            raise SystemExit(f"--set {assignment!r}: {value!r} is not a whole number") from None
    return out


def _amounts(args) -> list[int]:
    from common import console_fees, money
    out = [money.parse_major(text) for text in args.amount or []]
    out += list(args.minor or [])
    return out or list(console_fees.SAMPLE_AMOUNTS)


def cmd_preview(args) -> int:
    from common import console_fees, money
    try:
        current = console_fees.merchant_terms(args.merchant)
        currency = current.get("currency", "USD")
        amounts = _amounts(args)
        changes = _changes(args.set)
        if not changes:
            rows = [console_fees.format_row(console_fees.preview_capture(gross, current, args.account), currency)
                    for gross in amounts]
            out = {"merchant_id": args.merchant, "terms_version": current.get("version"), "currency": currency,
                   "pricing": {k: current.get(k) for k in console_fees.PRICING_FIELDS}, "captures": rows}
        else:
            rows = [console_fees.format_row(row, currency) for row in console_fees.compare(amounts, current, changes)]
            out = {"merchant_id": args.merchant, "terms_version": current.get("version"), "currency": currency,
                   "pricing": {k: current.get(k) for k in console_fees.PRICING_FIELDS},
                   "proposed": {k: console_fees.proposed(current, changes).get(k) for k in console_fees.PRICING_FIELDS},
                   "amounts": rows}
            if args.account and args.since:
                captures = console_fees.recent_captures(args.account, args.since, args.until)
                out["period"] = dict(console_fees.reprice(captures, current, changes), account_id=args.account,
                                     since=args.since, until=args.until)
    except console_fees.PreviewError as exc:
        raise SystemExit(f"fee-preview: {exc}") from None

    def table(out):
        print(f"{out['merchant_id']}: terms v{out['terms_version']} {out['currency']}, pricing {out['pricing']}")
        if "captures" in out:
            for row in out["captures"]:
                print(f"  capture {row['gross_display']:>12}  fee {row['fee_display']:>10}  net {row['net_display']:>12}  "
                      f"({row['effective_bps']} bps)")
                for leg in row["legs"]:
                    target = leg["ledger_account"] or leg["role"]
                    print(f"      {leg['side']:<6} {target:<32} {money.format_minor(leg['amount']):>12}")
            return
        print(f"  proposed {out['proposed']}")
        print(f"  {'amount':>12} {'fee now':>10} {'proposed':>10} {'change':>9} {'bps now':>7} {'bps then':>8}")
        for row in out["amounts"]:
            print(f"  {row['gross_display']:>12} {row['fee_now_display']:>10} {row['fee_proposed_display']:>10} "
                  f"{row['difference_display']:>9} {row['bps_now']:>7} {row['bps_proposed']:>8}")
        if "period" in out:
            p = out["period"]
            print(f"  {p['account_id']} {p['since']}..{p['until'] or 'now'}: {p['captures']} captures, charged "
                  f"{money.format_minor(p['charged'])}, under the current terms {money.format_minor(p['under_current_terms'])}, "
                  f"under the proposed {money.format_minor(p['under_proposed_terms'])} "
                  f"({money.format_minor(p['difference'])})")
    console_cli.emit(args, out, table)
    return 0


def register(sub) -> None:
    p = sub.add_parser("fee-preview", help="the fee of a capture under a merchant's terms, now or with proposed pricing")
    p.add_argument("--merchant", required=True)
    p.add_argument("--amount", action="append", metavar="DECIMAL", help="an amount in the merchant's currency (repeatable)")
    p.add_argument("--minor", action="append", type=int, metavar="MINOR", help="an amount in minor units (repeatable)")
    p.add_argument("--account", help="merchant account: name the ledger accounts; with --since, reprice its captures")
    p.add_argument("--set", action="append", metavar="FIELD=VALUE", help="proposed pricing: fee_bps, fee_min, fee_cap")
    p.add_argument("--since", metavar="YYYY-MM-DD")
    p.add_argument("--until", metavar="YYYY-MM-DD")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_preview, args))
