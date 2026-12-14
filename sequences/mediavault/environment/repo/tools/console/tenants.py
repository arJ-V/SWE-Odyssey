"""mvctl tenants: the console's tenant commands (`list` and `show` are mvctl's own).

    mvctl tenants plans                                       the plans and their default quotas
    mvctl tenants create ID --name NAME --plan PLAN [--quota SIZE] --reason WHY
    mvctl tenants rename ID --name NAME --reason WHY
    mvctl tenants set-plan ID --plan PLAN [--plan-quota] [--allow-below-usage] --reason WHY
    mvctl tenants set-quota ID --quota SIZE [--allow-below-usage] --reason WHY
    mvctl tenants history ID [--attribute PATH] [--limit N] [--json]
    mvctl tenants activity --operator NAME [--limit N] [--json]

SIZE is bytes or a binary size (`512MiB`, `8GiB`). Every change goes through the AdminAPI and is
recorded in the audit trail with the operator (MV_OPERATOR, or <user>@<host>) and the reason.
A quota change sets the quota and nothing else; `used_bytes` is never written by the console.
"""

from __future__ import annotations

import argparse

from tools.console import _api, _show

COMMAND = "tenants"
ACTIONS = ("plans", "create", "rename", "set-plan", "set-quota", "history", "activity")


def handles(argv: list[str]) -> bool:
    return len(argv) >= 2 and argv[0] == COMMAND and argv[1] in ACTIONS


def _size(text: str) -> int:
    try:
        return _show.parse_size(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="mvctl tenants", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="action", required=True)
    sub.add_parser("plans", help="the plans and their default quotas")
    p = sub.add_parser("create", help="create a tenant")
    p.add_argument("tenant")
    p.add_argument("--name", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--quota", type=_size, help="the plan's default when not given (enterprise has none)")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("rename", help="change a tenant's display name")
    p.add_argument("tenant")
    p.add_argument("--name", required=True)
    p.add_argument("--reason", required=True)
    p = sub.add_parser("set-plan", help="move a tenant to another plan")
    p.add_argument("tenant")
    p.add_argument("--plan", required=True)
    p.add_argument("--plan-quota", action="store_true", help="also set the quota to the new plan's default")
    p.add_argument("--allow-below-usage", action="store_true")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("set-quota", help="change a tenant's quota")
    p.add_argument("tenant")
    p.add_argument("--quota", type=_size, required=True)
    p.add_argument("--allow-below-usage", action="store_true",
                   help="set a quota below what the tenant uses now (its uploads are refused until it is under)")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("history", help="the audit trail of one tenant")
    p.add_argument("tenant")
    p.add_argument("--attribute", help="only changes of this attribute, e.g. quota_bytes or contract.clauses")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("activity", help="what one operator changed, across tenants")
    p.add_argument("--operator", required=True)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    return top


def _changed(answer: dict) -> None:
    if answer.get("unchanged"):
        print(f"{answer['tenant_id']}: nothing to change")
        return
    print(f"{answer['tenant_id']}: changed {', '.join(answer.get('changed', []))} (audit entry {answer['audit_entry']})")


def plans(client: _api.Client, args) -> None:
    rows = [dict(p, default_quota=_show.size(p["default_quota_bytes"]) if p["default_quota_bytes"] else "by contract")
            for p in client.get("/plans")["plans"]]
    _show.table(rows, [("plan", "name"), ("default quota", "default_quota"), ("", "summary")])


def create(client: _api.Client, args) -> None:
    body = {"tenant_id": args.tenant, "name": args.name, "plan": args.plan, "reason": args.reason}
    if args.quota is not None:
        body["quota_bytes"] = args.quota
    answer = client.post("/tenants", body)
    tenant = answer["tenant"]
    print(f"{tenant['tenant_id']}: created on plan {tenant['plan']} with a quota of {_show.size(tenant['quota_bytes'])} "
          f"(audit entry {answer['audit_entry']})")


def rename(client: _api.Client, args) -> None:
    current = client.get(_api.path("tenants", args.tenant))["tenant"]
    _changed(client.put(_api.path("tenants", args.tenant, "name"),
                        {"name": args.name, "reason": args.reason, "expect": current.get("name")}))


def set_plan(client: _api.Client, args) -> None:
    current = client.get(_api.path("tenants", args.tenant))["tenant"]
    _changed(client.put(_api.path("tenants", args.tenant, "plan"), {
        "plan": args.plan, "apply_plan_quota": args.plan_quota, "allow_below_usage": args.allow_below_usage,
        "reason": args.reason, "expect": current.get("plan")}))


def set_quota(client: _api.Client, args) -> None:
    current = client.get(_api.path("tenants", args.tenant))["tenant"]
    before = current.get("quota_bytes")
    answer = client.put(_api.path("tenants", args.tenant, "quota"), {
        "quota_bytes": args.quota, "allow_below_usage": args.allow_below_usage, "reason": args.reason,
        "expect": before})
    _changed(answer)
    if not answer.get("unchanged"):
        print(f"    quota {_show.size(before)} -> {_show.size(args.quota)}; "
              f"used {_show.size(current.get('used_bytes'))} as recorded")


def history(client: _api.Client, args) -> None:
    answer = client.get(_api.path("tenants", args.tenant, "history"), attribute=args.attribute, limit=args.limit)
    if args.json:
        _show.as_json(answer)
        return
    _show.entries(answer["entries"])
    if answer.get("next"):
        print(f"(more: --limit {args.limit * 2})")


def activity(client: _api.Client, args) -> None:
    answer = client.get("/audit", operator=args.operator, limit=args.limit)
    if args.json:
        _show.as_json(answer)
        return
    _show.entries(answer["entries"])


RUN = {"plans": plans, "create": create, "rename": rename, "set-plan": set_plan, "set-quota": set_quota,
       "history": history, "activity": activity}


def main(argv: list[str], client: _api.Client | None = None) -> int:
    args = parser().parse_args(argv[1:])
    return _api.run(COMMAND, RUN[args.action], client or _api.Client(), args)
