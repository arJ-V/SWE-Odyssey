"""planectl inventory: what each state object holds, and whether each of those objects exists.

For every state object (backend.state_key of each stack, as `plan` computes it) the objects its
managed resources stand for, and whether the account still has them:

    queue  table  topic  subscription  parameter  key  alias  bucket  role  role-policy

A queue policy, a bucket's encryption or lifecycle and the like are settings of an object, not objects,
and are not listed. Each object is `live`, `MISSING` (in state, not in the account: deleted outside
OpenTofu, or a state that was never cleaned up) or `not listed` (a region not looked in), and
`also in <key>` when another state object holds the same object.

This is a state inventory: it sees what some state object manages and nothing else. Objects no state
object holds are not listed.

    inventory                       every state object
    inventory --env dev             dev's state objects
    inventory --stack prod/notify   one stack's state object
    inventory --region us-west-2    also look in a region no stack's provider names

This reads every state object and lists the account to check existence: it needs the same credentials
as `plan`. It changes nothing. It prints what runs, so --json-out writes outside the repository only.
Exit code: 1 when planectl refuses a stack's state key or a listing failed, else 0.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from planectl import stacks as stacks_mod
from planectl.commands import common, live

WORD = "inventory"

# resource type -> (kind, name from the state attributes, region from the state attributes)
KINDS = {
    "aws_sqs_queue": ("queue", lambda i: i.get("name") or common.queue_name(i.get("id", "")),
                      lambda i: common.arn_region(i.get("arn"))),
    "aws_dynamodb_table": ("table", lambda i: i.get("name") or i.get("id"), lambda i: common.arn_region(i.get("arn"))),
    "aws_sns_topic": ("topic", lambda i: i.get("name") or common.arn_name(i.get("arn")),
                      lambda i: common.arn_region(i.get("arn"))),
    "aws_sns_topic_subscription": ("subscription", lambda i: i.get("arn") or i.get("id"),
                                   lambda i: common.arn_region(i.get("arn") or i.get("id"))),
    "aws_ssm_parameter": ("parameter", lambda i: i.get("name") or i.get("id"), lambda i: common.arn_region(i.get("arn"))),
    "aws_kms_key": ("key", lambda i: i.get("key_id") or i.get("id"), lambda i: common.arn_region(i.get("arn"))),
    "aws_kms_alias": ("alias", lambda i: i.get("name") or i.get("id"), lambda i: common.arn_region(i.get("arn"))),
    "aws_s3_bucket": ("bucket", lambda i: i.get("bucket") or i.get("id"), lambda i: i.get("region")),
    "aws_iam_role": ("role", lambda i: i.get("name") or i.get("id"), lambda i: None),
    "aws_iam_role_policy": ("role-policy", lambda i: f"{i.get('role')}:{i.get('name')}" if i.get("role") else i.get("id"),
                            lambda i: None),
}
KIND_ORDER = ("queue", "table", "topic", "subscription", "parameter", "key", "alias", "bucket", "role", "role-policy")


def register(sub) -> None:
    p = sub.add_parser("inventory", help="what each state object holds, and whether it exists (reads the account)",
                       description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--env", action="append", metavar="ENV", help="only this environment's state objects (repeatable)")
    p.add_argument("--stack", action="append", metavar="STACK", help="only this stack's state object (repeatable)")
    p.add_argument("--region", action="append", metavar="REGION", help="also look in this region (repeatable)")
    p.add_argument("--json", action="store_true", help="print the inventory as JSON")
    p.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    p.set_defaults(run=common.entry(run))


@dataclasses.dataclass
class Held:
    """An object a state object holds."""
    kind: str
    name: str
    region: str | None
    address: str
    live: bool | None = None
    also_in: list[str] = dataclasses.field(default_factory=list)

    @property
    def ident(self) -> tuple[str, str, str]:
        return common.identity(self.kind, self.name, self.region)


def held_objects(state: dict | None) -> list[Held]:
    found = []
    for inst in common.instances(state):
        spec = KINDS.get(inst.type)
        if spec is None:
            continue
        kind, name_of, region_of = spec
        name = name_of(inst)
        if name:
            found.append(Held(kind, str(name), region_of(inst), inst.address))
    return found


@dataclasses.dataclass
class Inventory:
    regions: list[str]
    states: list[dict]
    refused: list[dict]
    errors: list[str]


def collect(repo: Path, every: list, extra_regions: list[str] | None = None) -> Inventory:
    """Read every stack's state object and check that what it holds exists. Objects the account has
    beyond those are used for nothing and reported nowhere."""
    objects, refused = common.state_objects(every)
    errors: list[str] = []
    held_by: dict[str, list[Held]] = {}
    for obj in objects:
        try:
            held_by[obj.key] = held_objects(common.read_state(obj.key))
        except common.aws_errors() as exc:
            held_by[obj.key] = []
            errors.append(f"state object {obj.key}: {exc}")
    claims: dict[tuple, list[str]] = {}
    for key, held in held_by.items():
        for item in held:
            claims.setdefault(item.ident, [])
            if key not in claims[item.ident]:
                claims[item.ident].append(key)

    regions = common.regions(repo, extra_regions)
    kinds = {h.kind for held in held_by.values() for h in held}
    roles = {h.name.split(":", 1)[0] for held in held_by.values() for h in held if h.kind == "role-policy"}
    account = live.account(regions, kinds=kinds, policy_roles=roles)
    errors += account.errors
    present = {o.ident for o in account.objects if o.ident in claims}
    listed_regions = set(regions)
    for key, held in held_by.items():
        for item in held:
            region = item.region or "us-east-1"
            if item.kind not in common.GLOBAL_KINDS and region not in listed_regions:
                item.live = None                 # a region we did not list
            else:
                item.live = item.ident in present
            item.also_in = [k for k in claims.get(item.ident, []) if k != key]

    states = []
    for obj in objects:
        held = sorted(held_by[obj.key], key=lambda h: (KIND_ORDER.index(h.kind), h.name, h.address))
        states.append({"key": obj.key, "owner": obj.owner, "stacks": obj.names,
                       "objects": [dataclasses.asdict(h) for h in held]})
    return Inventory(regions=regions, states=states,
                     refused=[{"stack": s.name, "refused": message} for s, message in refused], errors=errors)


def render(inv: Inventory, chosen: set[str]) -> list[str]:
    lines = []
    for state in inv.states:
        if not chosen & set(state["stacks"]):
            continue
        shared = f": one state object for {len(state['stacks'])} stacks" if len(state["stacks"]) > 1 else ""
        lines.append(f"{state['key']}  ({', '.join(state['stacks'])}{shared})")
        if not state["objects"]:
            lines.append("  (no objects: nothing applied yet, or no state object)")
        rows = []
        for item in state["objects"]:
            status = {True: "live", False: "MISSING (in state, not in the account)", None: "not listed"}[item["live"]]
            if item["also_in"]:
                status += f"; also in {', '.join(item['also_in'])}"
            rows.append([item["kind"], item["name"], item["region"] or "-", status])
        lines += common.table(rows)
    for entry in inv.refused:
        if entry["stack"] in chosen:
            lines.append(f"{entry['stack']}: state not read: {entry['refused']}")
    return lines


def as_json(inv: Inventory, chosen: set[str]) -> dict:
    return {"regions": inv.regions, "states": [s for s in inv.states if chosen & set(s["stacks"])],
            "refused": [r for r in inv.refused if r["stack"] in chosen], "errors": inv.errors}


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "inventory")
    every = stacks_mod.discover(repo)
    chosen = {s.name for s in common.select_stacks(repo, args.stack, args.env)}
    inv = collect(repo, every, args.region)
    doc = as_json(inv, chosen)
    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True))
    else:
        for line in render(inv, chosen):
            common.say(line)
    for error in inv.errors:
        common.say(f"planectl inventory: {error}", sys.stderr)
    common.write_report(out, doc)
    shown = [s for s in inv.states if chosen & set(s["stacks"])]
    held = sum(len(s["objects"]) for s in shown)
    missing = sum(1 for s in shown for o in s["objects"] if o["live"] is False)
    shared = sum(1 for s in shown for o in s["objects"] if o["also_in"])
    refused = [r for r in inv.refused if r["stack"] in chosen]
    common.say(f"inventory: {len(shown)} state object(s), {held} object(s) in them, {missing} missing, {shared} held "
               f"by more than one state object; regions {', '.join(inv.regions)}"
               + (f"; {len(refused)} stack(s) refused" if refused else ""), sys.stderr)
    return 1 if refused or inv.errors else 0
