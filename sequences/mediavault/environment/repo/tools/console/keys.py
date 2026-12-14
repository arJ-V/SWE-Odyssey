"""mvctl keys: tenants' own encryption keys (docs/adr/0010-tenant-keys.md).

    mvctl keys list [--json]                         every registered tenant key and its state in KMS
    mvctl keys show ID [--json]                      one tenant's key
    mvctl keys register ID ALIAS --reason WHY        register a key the customer brought

The console registers a key; it never creates one. Account management creates the key and its
alias (`alias/mv-tenant-<name>`) first. Registration is refused for an alias that does not resolve
to an enabled symmetric key, one already registered to another tenant, and a tenant that already
stored assets. A registered key is not changed or removed here.
"""

from __future__ import annotations

import argparse

from tools.console import _api, _show

COMMAND = "keys"
ACTIONS = ("list", "show", "register")


def handles(argv: list[str]) -> bool:
    return len(argv) >= 1 and argv[0] == COMMAND


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="mvctl keys", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="action", required=True)
    p = sub.add_parser("list", help="every registered tenant key")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="one tenant's key")
    p.add_argument("tenant")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("register", help="register a key alias on a tenant")
    p.add_argument("tenant")
    p.add_argument("alias")
    p.add_argument("--reason", required=True)
    return top


def list_keys(client: _api.Client, args) -> None:
    keys = client.get("/keys")["keys"]
    if args.json:
        _show.as_json(keys)
        return
    _show.table(keys, [("tenant", "tenant_id"), ("alias", "alias"), ("key id", "key_id"), ("state", "key_state")])


def show(client: _api.Client, args) -> None:
    answer = client.get(_api.path("tenants", args.tenant, "key"))
    if args.json:
        _show.as_json(answer)
        return
    if not answer["kms_alias"]:
        print(f"{answer['tenant_id']}: no key of its own (objects use the default encryption)")
        return
    key = answer["key"]
    state = key["key_state"] if key.get("found") else "not found in KMS"
    print(f"{answer['tenant_id']}: {answer['kms_alias']}  key {key.get('key_id', '-')}  {state}")


def register(client: _api.Client, args) -> None:
    answer = client.put(_api.path("tenants", args.tenant, "key"), {"alias": args.alias, "reason": args.reason})
    if answer.get("unchanged"):
        print(f"{args.tenant}: {args.alias} is already registered")
        return
    print(f"{args.tenant}: registered {args.alias} (audit entry {answer['audit_entry']}); "
          "objects stored from now on are under it")


RUN = {"list": list_keys, "show": show, "register": register}


def main(argv: list[str], client: _api.Client | None = None) -> int:
    args = parser().parse_args(argv[1:])
    return _api.run(COMMAND, RUN[args.action], client or _api.Client(), args)
