"""mvctl contracts: what was agreed with a customer beyond its plan (docs/adr/0009-tenant-contracts.md).

    mvctl contracts show ID [--json]                          the contract of one tenant, clause by clause
    mvctl contracts set ID CLAUSE (--text TEXT | --file PATH) --reason WHY
                                                              add a clause, or change its wording
    mvctl contracts remove ID CLAUSE --reason WHY             take a clause out
    mvctl contracts signed ID YYYY-MM-DD --reason WHY         the date the contract was signed
    mvctl contracts history ID [--clause CLAUSE] [--limit N]  how the contract got here

A clause's wording is stored exactly as given and is never interpreted by the console. With
`--file`, the file's text is the wording, less one final newline. The console refuses wording that
starts or ends with whitespace rather than trimming it. A change is made only if the clause still
reads as it did when the command looked at it; otherwise the command says so and changes nothing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tools.console import _api, _show

COMMAND = "contracts"
ACTIONS = ("show", "set", "remove", "signed", "history")


def handles(argv: list[str]) -> bool:
    return len(argv) >= 1 and argv[0] == COMMAND


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="mvctl contracts", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("show", help="one tenant's contract")
    p.add_argument("tenant")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("set", help="add a clause or change its wording")
    p.add_argument("tenant")
    p.add_argument("clause")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--file", type=Path)
    p.add_argument("--reason", required=True)
    p = sub.add_parser("remove", help="take a clause out of the contract")
    p.add_argument("tenant")
    p.add_argument("clause")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("signed", help="set the date the contract was signed")
    p.add_argument("tenant")
    p.add_argument("date")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("history", help="changes to one tenant's contract, newest first")
    p.add_argument("tenant")
    p.add_argument("--clause")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    return top


def wording(args) -> str:
    if args.text is not None:
        return args.text
    text = args.file.read_text(encoding="utf-8")
    return text[:-1] if text.endswith("\n") else text


def _contract(client: _api.Client, tenant: str) -> dict:
    return client.get(_api.path("tenants", tenant, "contract"))


def show(client: _api.Client, args) -> None:
    contract = _contract(client, args.tenant)
    if args.json:
        _show.as_json(contract)
        return
    print(f"{contract['tenant_id']}  signed {contract.get('signed') or '-'}")
    if not contract["clauses"]:
        print("    no clauses")
    for name, text in sorted(contract["clauses"].items()):
        print(f"    {name}: {text}")


def set_clause(client: _api.Client, args) -> None:
    text = wording(args)
    seen = _contract(client, args.tenant)["clauses"].get(args.clause)
    answer = client.put(_api.path("tenants", args.tenant, "contract", "clauses", args.clause),
                        {"text": text, "reason": args.reason, "expect": seen})
    if answer.get("unchanged"):
        print(f"{args.tenant}: {args.clause} already reads so; nothing changed")
        return
    print(f"{args.tenant}: {args.clause} {'added' if seen is None else 'changed'} (audit entry {answer['audit_entry']})")
    if seen is not None:
        print(f"    was: {seen}")
    print(f"    now: {text}")


def remove(client: _api.Client, args) -> None:
    seen = _contract(client, args.tenant)["clauses"].get(args.clause)
    if seen is None:
        print(f"mvctl contracts: {args.tenant} has no clause {args.clause}", file=sys.stderr)
        raise SystemExit(1)
    answer = client.delete(_api.path("tenants", args.tenant, "contract", "clauses", args.clause),
                           {"reason": args.reason, "expect": seen})
    print(f"{args.tenant}: {args.clause} removed (audit entry {answer['audit_entry']})")
    print(f"    was: {seen}")


def signed(client: _api.Client, args) -> None:
    seen = _contract(client, args.tenant).get("signed")
    answer = client.put(_api.path("tenants", args.tenant, "contract", "signed"),
                        {"signed": args.date, "reason": args.reason, "expect": seen})
    if answer.get("unchanged"):
        print(f"{args.tenant}: signed is already {args.date}")
        return
    print(f"{args.tenant}: signed {seen or '-'} -> {args.date} (audit entry {answer['audit_entry']})")


def history(client: _api.Client, args) -> None:
    attribute = f"contract.clauses.{args.clause}" if args.clause else "contract"
    answer = client.get(_api.path("tenants", args.tenant, "history"), attribute=attribute, limit=args.limit)
    if args.json:
        _show.as_json(answer)
        return
    _show.entries(answer["entries"])


RUN = {"show": show, "set": set_clause, "remove": remove, "signed": signed, "history": history}


def main(argv: list[str], client: _api.Client | None = None) -> int:
    args = parser().parse_args(argv[1:])
    return _api.run(COMMAND, RUN[args.action], client or _api.Client(), args)
