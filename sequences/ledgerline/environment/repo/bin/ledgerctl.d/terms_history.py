"""ledgerctl terms-history: how a merchant's terms came to be (docs/runbooks/console-terms-history.md).

    ledgerctl terms-history MERCHANT                     every structured field, standard or not, and the
                                                         change that set it; then the changes in order
    ledgerctl terms-history MERCHANT --since DATE        only the changes since DATE
    ledgerctl terms-history MERCHANT --check             the audit against the row's version
"""

from __future__ import annotations

import json

from common import console_cli


def history(merchant_id: str) -> dict:
    from common import console_terms_history, terms
    row = terms.lookup(merchant_id, fresh=True)
    if row is None:
        raise SystemExit(f"no terms for {merchant_id}")
    changes = console_terms_history.timeline(console_cli.audit_entries(f"terms:{merchant_id}"))
    return {"merchant_id": merchant_id, "version": row.get("version"), "updated_by": row.get("updated_by"),
            "updated_at": row.get("updated_at"), "fields": console_terms_history.fields_view(row, changes),
            "changes": changes, "clause_changes": console_terms_history.clause_changes(changes),
            "problems": console_terms_history.check_versions(row, changes)}


def cmd_history(args) -> int:
    from common import console_terms_history
    out = history(args.merchant)
    if args.since:
        out["changes"] = console_terms_history.changed_between(out["changes"], args.since, args.until)
    if args.check:
        print(json.dumps({"merchant_id": out["merchant_id"], "version": out["version"], "problems": out["problems"]}))
        return 1 if out["problems"] else 0

    def table(out):
        print(f"{out['merchant_id']}: terms version {out['version']}, last changed by {out['updated_by']} "
              f"at {out['updated_at']}")
        print(f"  {'field':<24} {'value':<18} {'standard':<12} {'state':<26} set in")
        for line in out["fields"]:
            source = line.get("set_in") or {}
            where = f"v{source['version']} {source['at']} {source['by']}" if source else ""
            print(f"  {line['field']:<24} {json.dumps(line['value']):<18} {json.dumps(line['standard']):<12} "
                  f"{line['state']:<26} {where}")
        print("  changes:")
        for change in out["changes"]:
            names = change["fields"] or change["clauses"]
            print(f"  v{change['version'] if change['version'] is not None else '?':<3} {change['at']}  {change['by']:<11} "
                  f"{change['action']:<14} {', '.join(names)}")
        for problem in out["problems"]:
            print(f"  note: {problem}")
    console_cli.emit(args, out, table)
    return 0


def register(sub) -> None:
    p = sub.add_parser("terms-history", help="a merchant's terms: every structured field and who changed what, when")
    p.add_argument("merchant")
    p.add_argument("--since", metavar="YYYY-MM-DD", help="only changes from this day on")
    p.add_argument("--until", metavar="YYYY-MM-DD")
    p.add_argument("--check", action="store_true", help="only check the audit against the row's version")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_history, args))
