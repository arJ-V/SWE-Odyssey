#!/usr/bin/env python3
"""access-review: the grants this repository makes, role by role, from state.

For every house role in the stacks' state objects: who may assume it, and what each of its inline
policies allows on which objects, with the owner of each object from the catalog. It is the input to
the half-yearly access review (ADR 0018, docs/runbooks/iam-grants.md) and answers the review's two
questions without a plan or an account session:

    tools/access-review/access_review.py                       # every role, every grant
    tools/access-review/access_review.py --env prod --findings # only what the review must look at
    tools/access-review/access_review.py --resource tp-prod-orders-orders
                                                               # who is granted this object
    tools/access-review/access_review.py --format json --out /tmp/access.json

Findings, by id (FAIL lines exit 1; NOTE lines are what a reviewer reads, they never fail):

    AR-001 FAIL  an action on resource "*" (other than the few actions AWS only grants on "*")
    AR-002 FAIL  a wildcard over object names (tp-prod-*), not an object or an object prefix
    AR-003 FAIL  an object of another environment
    AR-004 FAIL  a trust policy that is not a list of AWS service principals
    AR-005 FAIL  a managed policy attached to a house role
    AR-006 FAIL  iam:PassRole on anything but one named role of the same environment
    AR-007 FAIL  a wildcard in an action name (dynamodb:Get*, s3:*)
    AR-101 NOTE  a grant on another service's object (its owner approves it, ADR 0018)
    AR-102 NOTE  a delete action

It reads state objects only (tools/inventory/statefiles.py): the policy resources the stacks declare
(aws_iam_role_policy, aws_iam_role_policy_attachment) and each role's trust policy.
"""

from __future__ import annotations

import argparse
import dataclasses
import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "inventory"))

import statefiles  # noqa: E402
from planectl import stacks as stacks_mod  # noqa: E402

# Actions AWS grants only on "*" (no resource-level permissions); a grant of them on "*" is not AR-001.
STAR_ONLY = {"sts:getcalleridentity", "kms:listaliases", "kms:listkeys", "sqs:listqueues", "sns:listtopics",
             "s3:listallmybuckets", "dynamodb:listtables", "ssm:describeparameters", "ecs:listclusters",
             "cloudwatch:putmetricdata", "logs:describeloggroups", "xray:puttracesegments",
             "xray:puttelemetryrecords", "ses:getsendquota"}
WRITE_VERBS = ("put", "delete", "update", "create", "send", "publish", "write", "batchwrite", "restore",
               "tag", "untag", "set", "add", "remove", "start", "stop", "invoke", "change", "encrypt",
               "generatedatakey", "pass", "attach", "detach", "purge", "abort", "copy", "upload", "replicate",
               "runtask", "transact")
LEVELS = {"FAIL": 0, "NOTE": 1}


@dataclasses.dataclass
class Grant:
    role: str
    stack: str
    policy: str
    sid: str
    effect: str
    actions: list[str]
    resources: list[str]
    conditions: bool

    @property
    def access(self) -> str:
        kinds = {access_of(a) for a in self.actions}
        return "write" if "write" in kinds else "read"


@dataclasses.dataclass
class Role:
    name: str
    stack: str
    owner: str
    principals: list[str]
    principal_kinds: list[str]
    grants: list[Grant]
    managed: list[str]


@dataclasses.dataclass
class Finding:
    rule: str
    level: str
    role: str
    stack: str
    what: str

    def line(self) -> str:
        return f"{self.level} {self.rule} {self.stack} {self.role}: {self.what}"


# --- policy documents ---------------------------------------------------------------------------------

def as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def statements(document) -> list[dict]:
    if isinstance(document, str):
        try:
            document = json.loads(document)
        except ValueError:
            return []
    if not isinstance(document, dict):
        return []
    return [s for s in as_list(document.get("Statement")) if isinstance(s, dict)]


def access_of(action: str) -> str:
    verb = action.split(":", 1)[-1].lower()
    if verb == "*" or verb.startswith(WRITE_VERBS):
        return "write"
    return "read"


def principals_of(trust_document) -> tuple[list[str], list[str]]:
    """(principals, their kinds) of a trust policy's Allow statements."""
    found, kinds = [], []
    for stmt in statements(trust_document):
        if stmt.get("Effect") != "Allow":
            continue
        principal = stmt.get("Principal")
        if principal == "*" or principal is None:
            found.append("*")
            kinds.append("anyone")
            continue
        for kind, values in (principal.items() if isinstance(principal, dict) else []):
            for value in as_list(values):
                found.append(str(value))
                kinds.append(kind)
    return found, kinds


# --- names and owners -----------------------------------------------------------------------------------

def object_name(arn: str) -> tuple[str, str]:
    """(kind, name) of an ARN a grant names; name is the object's, without object keys or sub-ids."""
    parts = arn.split(":", 5)
    if len(parts) < 6 or parts[0] != "arn":
        return "other", arn
    service, rest = parts[2], parts[5]
    if service == "s3":
        return "bucket", rest.split("/", 1)[0]
    if service == "dynamodb":
        return "table", rest.split("/")[1] if "/" in rest else rest
    if service == "ssm":
        return "parameter", "/" + rest.split("/", 1)[1] if rest.startswith("parameter/") else rest
    if service == "iam":
        return rest.split("/", 1)[0], rest.split("/")[-1]
    if service == "kms":
        return rest.split("/", 1)[0], rest.split("/", 1)[-1]
    if service == "logs":
        return "log-group", rest.split(":")[1] if rest.startswith("log-group:") else rest
    if service == "ecs":
        return rest.split("/", 1)[0], rest.split("/", 1)[-1].split(":")[0]      # a task definition's revisions
    if service in ("sqs", "sns"):
        return ("queue" if service == "sqs" else "topic"), rest.split(":")[0]
    if service == "lambda":
        return "function", rest.split(":")[1] if rest.startswith("function:") else rest
    kind = {"ses": "identity", "events": "rule"}.get(service, service)
    return kind, rest.split("/", 1)[-1]


class Owners:
    """Who owns a named object: the environment and service its name says, the team the catalog says."""

    def __init__(self, repo: Path):
        self.services = stacks_mod.services(repo)
        self.envs = set(stacks_mod.environment_order(repo))
        self.by_length = sorted(self.services, key=len, reverse=True)

    def of(self, name: str) -> tuple[str | None, str | None]:
        """(env, service) of a house name: tp-<env>-<service>-<purpose>[-<acct>], /tp/<env>/<service>/...,
        alias/tp-<env>-..., /aws/lambda/tp-<env>-...; (None, None) for anything else."""
        text = name
        for prefix in ("alias/", "/aws/lambda/", "/aws/ecs/"):
            if text.startswith(prefix):
                text = text[len(prefix):]
        if text.startswith("/tp/"):
            parts = text.split("/")
            env = parts[2] if len(parts) > 2 else None
            service = parts[3] if len(parts) > 3 and parts[3] in self.services else None
            return (env if env in self.envs else None), service
        match = re.match(r"^tp-([a-z0-9]+)-(.+)$", text)
        if not match or match.group(1) not in self.envs:
            return None, None
        rest = match.group(2)
        for service in self.by_length:
            if rest == service or rest.startswith(service + "-"):
                return match.group(1), service
        return match.group(1), None

    def team(self, service: str | None) -> str:
        entry = self.services.get(service) if service else None
        return str(entry.get("owner")) if isinstance(entry, dict) and entry.get("owner") else "unknown"


# --- reading roles from state ---------------------------------------------------------------------------

def roles_from(repo: Path, loaded: list[statefiles.Loaded]) -> list[Role]:
    owners = Owners(repo)
    found: list[Role] = []
    for item in loaded:
        stack = item.stack
        by_role: dict[str, Role] = {}
        for res in item.resources:
            if res.type == "aws_iam_role":
                name = str(res.get("name"))
                principals, kinds = principals_of(res.get("assume_role_policy"))
                env, service = owners.of(name)
                by_role[name] = Role(name, stack.name, owners.team(service or stack.service), principals, kinds, [], [])
        for res in item.resources:
            role = by_role.get(str(res.get("role")))
            if res.type == "aws_iam_role_policy_attachment" and role:
                role.managed.append(str(res.get("policy_arn")))
            if res.type != "aws_iam_role_policy" or role is None:
                continue
            for n, stmt in enumerate(statements(res.get("policy"))):
                role.grants.append(Grant(role.name, stack.name, str(res.get("name")), str(stmt.get("Sid") or n),
                                         str(stmt.get("Effect", "Allow")),
                                         [str(a) for a in as_list(stmt.get("Action") or stmt.get("NotAction"))],
                                         [str(r) for r in as_list(stmt.get("Resource") or stmt.get("NotResource"))],
                                         bool(stmt.get("Condition"))))
        found += sorted(by_role.values(), key=lambda r: r.name)
    return found


# --- review rules ---------------------------------------------------------------------------------------------

def object_wildcard(arn: str) -> bool:
    """A wildcard over object names, not a part of one object: tp-prod-* or table/* is one; a bucket's
    <arn>/<prefix>/*, a parameter path's /*, a named table's index/* or a task definition's revisions
    (:*) are not."""
    kind, _ = object_name(arn)
    if kind == "identity":
        return False          # SES identities: the account's verified senders, granted as identity/*
    if kind == "bucket":
        return any(c in arn.split(":::", 1)[-1].split("/", 1)[0] for c in "*?")
    text = arn[:-2] if arn.endswith(("/*", ":*")) else arn
    _, name = object_name(text)
    return any(c in name for c in "*?") or name in ("", "table", "parameter")


def review(repo: Path, roles: list[Role]) -> list[Finding]:
    owners = Owners(repo)
    findings = []
    for role in roles:
        env, service = owners.of(role.name)
        for principal, kind in zip(role.principals, role.principal_kinds):
            if kind != "Service" or not principal.endswith(".amazonaws.com"):
                findings.append(Finding("AR-004", "FAIL", role.name, role.stack,
                                        f"trust policy allows {kind} principal {principal}"))
        for arn in role.managed:
            findings.append(Finding("AR-005", "FAIL", role.name, role.stack, f"managed policy {arn} attached"))
        for grant in role.grants:
            if grant.effect != "Allow":
                continue
            where = f"policy {grant.policy}, statement {grant.sid}"
            actions = [a.lower() for a in grant.actions]
            wild = [a for a in grant.actions if "*" in a or "?" in a]
            if wild:
                findings.append(Finding("AR-007", "FAIL", role.name, role.stack,
                                        f"{where}: action {', '.join(wild)} is a wildcard"))
            for resource in grant.resources:
                if resource == "*":
                    wide = [a for a in grant.actions if a.lower() not in STAR_ONLY]
                    if wide:
                        findings.append(Finding("AR-001", "FAIL", role.name, role.stack,
                                                f"{where}: {', '.join(wide)} on *"))
                    continue
                kind, name = object_name(resource)
                if object_wildcard(resource):
                    findings.append(Finding("AR-002", "FAIL", role.name, role.stack,
                                            f"{where}: {resource} is a wildcard over {kind} names"))
                obj_env, obj_service = owners.of(name)
                if env and obj_env and obj_env != env:
                    findings.append(Finding("AR-003", "FAIL", role.name, role.stack,
                                            f"{where}: {kind} {name} belongs to {obj_env}"))
                elif obj_service and service and obj_service != service:
                    findings.append(Finding("AR-101", "NOTE", role.name, role.stack,
                                            f"{where}: {grant.access} on {kind} {name}, owned by "
                                            f"{owners.team(obj_service)} ({obj_service})"))
            if "iam:passrole" in actions or "iam:*" in actions:
                bad = [r for r in grant.resources if object_name(r)[0] != "role" or object_wildcard(r)
                       or (env and owners.of(object_name(r)[1])[0] not in (env,))]
                if bad:
                    findings.append(Finding("AR-006", "FAIL", role.name, role.stack,
                                            f"{where}: iam:PassRole on {', '.join(bad)}"))
            deletes = [a for a in grant.actions if a.split(":", 1)[-1].lower().startswith("delete")]
            if deletes:
                findings.append(Finding("AR-102", "NOTE", role.name, role.stack,
                                        f"{where}: {', '.join(deletes)} on {', '.join(grant.resources)}"))
    return sorted(findings, key=lambda f: (LEVELS[f.level], f.rule, f.stack, f.role, f.what))


def who_can(roles: list[Role], query: str) -> list[tuple[Role, Grant, str]]:
    """Grants that name an object matching `query` (a name, an ARN, or a pattern with * and ?)."""
    pattern = query if any(c in query for c in "*?") else None
    hits = []
    for role in roles:
        for grant in role.grants:
            for resource in grant.resources:
                kind, name = object_name(resource)
                candidates = (name, resource)
                if pattern and any(fnmatch.fnmatchcase(c, pattern) for c in candidates):
                    hits.append((role, grant, resource))
                elif not pattern and (query in candidates or (resource.endswith("*") and resource != "*" and
                                                              fnmatch.fnmatchcase(query, resource))):
                    hits.append((role, grant, resource))
    return hits


# --- output -----------------------------------------------------------------------------------------------

def render_roles(roles: list[Role]) -> list[str]:
    lines = []
    for role in roles:
        lines.append(f"{role.name}  ({role.stack}, {role.owner})")
        lines.append(f"  assumed by: {', '.join(role.principals) or 'nobody'}")
        rows = []
        for grant in role.grants:
            effect = "" if grant.effect == "Allow" else f"{grant.effect.upper()} "
            cond = " (with conditions)" if grant.conditions else ""
            for resource in grant.resources:
                rows.append([grant.policy, grant.access, effect + ", ".join(grant.actions), resource + cond])
        lines += statefiles.columns(rows, indent=4) or ["    no inline policy"]
        for arn in role.managed:
            lines.append(f"    managed policy {arn}")
        lines.append("")
    return lines


def main(argv: list[str] | None = None, repo: Path = statefiles.REPO) -> int:
    parser = argparse.ArgumentParser(prog="access-review", description=__doc__.split("\n\n")[1],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    statefiles.add_arguments(parser)
    parser.add_argument("--findings", action="store_true", help="only the findings, not every grant")
    parser.add_argument("--resource", metavar="NAME", help="the roles granted an object (a name, an ARN or a pattern)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        out = statefiles.report_path(args.out, repo)
        objects, refused = statefiles.group(statefiles.select(repo, args.stack, args.env))
        loaded = statefiles.load(statefiles.source_from(args), objects)
    except statefiles.ReportError as exc:
        print(f"access-review: {exc}", file=sys.stderr)
        return 1
    roles = roles_from(repo, loaded)
    findings = review(repo, roles)
    hits = who_can(roles, args.resource) if args.resource else None

    if args.format == "json":
        doc = {"roles": [dataclasses.asdict(r) for r in roles], "findings": [dataclasses.asdict(f) for f in findings],
               "refused": [{"stack": s.name, "message": m} for s, m in refused]}
        if hits is not None:
            doc = {"resource": args.resource, "refused": doc["refused"],
                   "grants": [{"role": r.name, "stack": r.stack, "owner": r.owner, "policy": g.policy,
                               "access": g.access, "actions": g.actions, "resource": res} for r, g, res in hits]}
        text = json.dumps(doc, indent=1, sort_keys=True)
    else:
        lines = []
        if hits is not None:
            rows = [[r.name, r.stack, g.access, ", ".join(g.actions), res] for r, g, res in hits]
            lines += statefiles.columns(rows, indent=0) or [f"no role in these stacks is granted {args.resource}"]
        else:
            if not args.findings:
                lines += render_roles(roles)
            lines += [f.line() for f in findings]
        lines += [f"refused: {s.name}: {m}" for s, m in refused]
        lines += [f"no state: {i.obj.key}" for i in loaded if not i.present]
        fails = sum(f.level == "FAIL" for f in findings)
        lines.append(f"access-review: {len(roles)} role(s), {sum(len(r.grants) for r in roles)} statement(s); "
                     f"{fails} finding(s), {len(findings) - fails} note(s), {len(refused)} refused")
        text = "\n".join(lines)
    statefiles.emit(text, out)
    if refused:
        return 1
    return 1 if hits is None and any(f.level == "FAIL" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
