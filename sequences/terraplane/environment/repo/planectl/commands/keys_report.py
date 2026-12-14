"""planectl keys report: customer-managed keys, the aliases that name them, the buckets encrypted with
them, and the roles our state lets use them.

Four tables. Like `inventory` this is a state report: it starts from what our state objects hold and
follows what those point at; keys and aliases no state object holds or names are not listed.

    keys        every key a state object holds, or that an alias or a bucket in state points at: its key
                state (Enabled, PendingDeletion, ...), rotation, its env, service and owner tags, the
                aliases in state that name it, and the state object that holds it
    aliases     every alias a state object holds: the key it points at as it runs, and that key's env tag
    buckets     every bucket a state object holds: the default encryption that runs (S3-managed, or a
                KMS key: the alias or key it names and the key that resolves to)
    key users   roles whose inline policies in state allow a kms: action, and on which keys. Grants
                made outside the repository are not in state, so they are not seen here.

then NOTE lines for what usually deserves a second look, none of which fails anything:

    NOTE keys alias alias/tp-<env>-...: points at a key whose env tag is <other env>
    NOTE keys bucket <name> (<env>/<service>): encrypted with a key whose env tag is <other env>
    NOTE keys key <id>: pending deletion, and still named by <aliases or buckets>
    NOTE keys key <id>: rotation is off

The state objects are found with backend.state_key, as `plan` finds them; a stack planectl refuses a
state key for is reported and its state is not read. This reads the account and changes nothing; it
prints key ids and bucket settings that run, so --json-out writes outside the repository only. Exit
code: 1 when a stack is refused or a listing failed, else 0.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from pathlib import Path

from planectl import stacks as stacks_mod
from planectl.commands import common, live

WORD = "keys"
ALIAS_ENV = re.compile(r"^alias/tp-([a-z0-9]+)-")


def register(sub) -> None:
    p = sub.add_parser("keys", help="keys: keys report lists the keys, aliases and bucket encryption our state holds (reads the account)")
    ksub = p.add_subparsers(dest="keys_command", required=True, metavar="report")
    pp = ksub.add_parser("report", help="customer-managed keys, aliases, bucket encryption and key users",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pp.add_argument("--env", action="append", metavar="ENV", help="only what belongs to this environment (repeatable)")
    pp.add_argument("--region", action="append", metavar="REGION", help="also look in this region (repeatable)")
    pp.add_argument("--json", action="store_true", help="print the report as JSON")
    pp.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    pp.set_defaults(run=common.entry(run))


# --- the state side -----------------------------------------------------------------------------------

@dataclasses.dataclass
class StateSide:
    keys: dict = dataclasses.field(default_factory=dict)          # key id -> {state_key, address, rotation}
    aliases: dict = dataclasses.field(default_factory=dict)       # alias name -> {state_key, address, target}
    buckets: dict = dataclasses.field(default_factory=dict)       # bucket -> {state_key, stack, env, address}
    grants: list = dataclasses.field(default_factory=list)        # {role, policy, actions, resources, state_key}


def _statements(document) -> list[dict]:
    if isinstance(document, str):
        try:
            document = json.loads(document)
        except ValueError:
            return []
    statements = (document or {}).get("Statement") or []
    return [s for s in (statements if isinstance(statements, list) else [statements]) if isinstance(s, dict)]


def _as_list(value) -> list:
    return value if isinstance(value, list) else ([] if value is None else [value])


def kms_grants(policy) -> list[tuple[list[str], list[str]]]:
    """(kms actions, resources) of every Allow statement of a policy document that names a kms: action."""
    found = []
    for statement in _statements(policy):
        if statement.get("Effect") != "Allow":
            continue
        actions = [str(a) for a in _as_list(statement.get("Action")) if str(a).lower().startswith("kms:") or str(a) == "*"]
        if actions:
            found.append((sorted(actions), [str(r) for r in _as_list(statement.get("Resource"))]))
    return found


def state_side(objects: list) -> tuple[StateSide, list[str]]:
    side, errors = StateSide(), []
    for obj in objects:
        try:
            state = common.read_state(obj.key)
        except common.aws_errors() as exc:
            errors.append(f"state object {obj.key}: {exc}")
            continue
        owner = next((s for s in obj.stacks if s.name == obj.owner), obj.stacks[0])
        for inst in common.instances(state):
            where = {"state_key": obj.key, "address": inst.address}
            if inst.type == "aws_kms_key":
                side.keys[inst.get("key_id") or inst.get("id")] = where | {"rotation": inst.get("enable_key_rotation"),
                                                                          "region": common.arn_region(inst.get("arn"))}
            elif inst.type == "aws_kms_alias":
                side.aliases[inst.get("name") or inst.get("id")] = where | {"target": inst.get("target_key_id"),
                                                                             "arn": inst.get("arn")}
            elif inst.type == "aws_s3_bucket":
                side.buckets[inst.get("bucket") or inst.get("id")] = where | {"stack": owner.name, "env": owner.env,
                                                                             "region": inst.get("region")}
            elif inst.type == "aws_iam_role_policy":
                for actions, resources in kms_grants(inst.get("policy")):
                    side.grants.append({"role": inst.get("role"), "policy": inst.get("name"), "actions": actions,
                                        "resources": resources, "state_key": obj.key})
    return side, errors


# --- the account side ---------------------------------------------------------------------------------

def bucket_encryption(name: str, region: str | None) -> dict:
    """The default encryption a bucket runs with: {"algorithm", "key"} (key: what the rule names)."""
    s3 = common.client("s3", region or "us-east-1")
    try:
        rules = s3.get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"].get("Rules") or []
    except common.aws_errors()[0] as exc:
        code = common.error_code(exc)
        if code in ("ServerSideEncryptionConfigurationNotFoundError", "NoSuchBucket"):
            return {"algorithm": None, "key": None, "error": code}
        raise
    default = (rules[0].get("ApplyServerSideEncryptionByDefault") or {}) if rules else {}
    return {"algorithm": default.get("SSEAlgorithm"), "key": default.get("KMSMasterKeyID")}


def resolve_key(named: str | None, region: str, aliases: dict) -> str | None:
    """The key id a key reference resolves to: a key id, a key ARN, an alias name or an alias ARN."""
    if not named:
        return None
    text = str(named)
    if ":alias/" in text:
        text = "alias/" + text.split(":alias/", 1)[1]
    if text.startswith("alias/"):
        alias = aliases.get((region, text))
        return alias.detail.get("target_key_id") if alias else None
    return text.rsplit("/", 1)[-1] if text.startswith("arn:") else text


def env_of_alias(name: str) -> str | None:
    match = ALIAS_ENV.match(name)
    return match.group(1) if match else None


@dataclasses.dataclass
class Report:
    keys: list[dict]
    aliases: list[dict]
    buckets: list[dict]
    users: list[dict]
    notes: list[str]
    refused: list[dict]
    errors: list[str]
    regions: list[str]


def collect(repo: Path, every: list, extra_regions: list[str] | None = None) -> Report:
    """The keys, aliases and buckets our state objects hold, as they run, and the keys those point at."""
    objects, refused = common.state_objects(every)
    side, errors = state_side(objects)
    regions = common.regions(repo, extra_regions)
    account = live.account(regions, kinds={"key", "alias"})
    errors += account.errors
    keys = {(o.region, o.name): o for o in account.of_kind("key")}
    aliases = {(o.region, o.name): o for o in account.of_kind("alias")}   # to resolve what state names
    notes: list[str] = []

    bucket_rows = []
    for name, held in sorted(side.buckets.items()):
        region = held.get("region") or "us-east-1"
        try:
            enc = bucket_encryption(name, region)
        except common.aws_errors() as exc:
            errors.append(f"bucket {name}: {exc}")
            continue
        key_id = resolve_key(enc.get("key"), region, aliases) if enc.get("algorithm") == "aws:kms" else None
        bucket_rows.append({"bucket": name, "stack": held["stack"], "env": held["env"], "region": region,
                            "algorithm": enc.get("algorithm"), "named": enc.get("key"), "key": key_id})

    alias_rows = []
    for name, held in sorted(side.aliases.items()):
        region = common.arn_region(held.get("arn")) or held.get("region") or "us-east-1"
        alias = aliases.get((region, name))
        alias_rows.append({"alias": name, "region": region, "live": alias is not None,
                           "target": alias.detail.get("target_key_id") if alias else held.get("target"),
                           "state_key": held["state_key"]})

    wanted = {(k.get("region") or "us-east-1", key_id) for key_id, k in side.keys.items()}
    wanted |= {(a["region"], a["target"]) for a in alias_rows if a["target"]}
    wanted |= {(b["region"], b["key"]) for b in bucket_rows if b["key"]}
    for ident in wanted:
        if ident in keys:
            key = keys[ident]
            live.describe(key)
            try:
                status = common.client("kms", key.region).get_key_rotation_status(KeyId=key.name)
                key.detail["rotation"] = bool(status.get("KeyRotationEnabled"))
            except common.aws_errors():
                key.detail["rotation"] = None

    key_rows = []
    for region, key_id in sorted(wanted):
        key, held = keys.get((region, key_id)), side.keys.get(key_id)
        named_by = sorted(a["alias"] for a in alias_rows if (a["region"], a["target"]) == (region, key_id))
        key_rows.append({"key": key_id, "region": region, "live": key is not None,
                         "state": key.detail.get("state") if key else None,
                         "rotation": key.detail.get("rotation") if key else None, "tags": key.tags if key else {},
                         "aliases": named_by, "state_key": held["state_key"] if held else None,
                         "address": held["address"] if held else None})
        if key and key.detail.get("rotation") is False and key.detail.get("state") == "Enabled":
            notes.append(f"key {key_id} ({region}): rotation is off")
        if key and key.detail.get("state") == "PendingDeletion":
            users = named_by + [b["bucket"] for b in bucket_rows if (b["region"], b["key"]) == (region, key_id)]
            if users:
                notes.append(f"key {key_id} ({region}): pending deletion, and still named by {', '.join(users)}")
    for row in alias_rows:
        key = keys.get((row["region"], row["target"]))
        row["target_env"] = key.tags.get("env") if key else None
        named_env = env_of_alias(row["alias"])
        if named_env and row["target_env"] and row["target_env"] != named_env:
            notes.append(f"alias {row['alias']} ({row['region']}): points at a key whose env tag is {row['target_env']}")
    for row in bucket_rows:
        key = keys.get((row["region"], row["key"])) if row["key"] else None
        row["key_env"] = key.tags.get("env") if key else None
        row["key_state"] = key.detail.get("state") if key else None
        if key and row["key_env"] and row["key_env"] != row["env"]:
            notes.append(f"bucket {row['bucket']} ({row['stack']}): encrypted with a key whose env tag is {row['key_env']}")
        if row["algorithm"] == "aws:kms" and key is None:
            notes.append(f"bucket {row['bucket']} ({row['stack']}): names {row['named']}, which is not a customer-managed "
                         f"key in {row['region']}")
    user_rows = []
    for grant in side.grants:
        targets = []
        for resource in grant["resources"]:
            if resource == "*":
                targets.append("every key")
            elif ":alias/" in resource:
                targets.append("alias/" + resource.split(":alias/", 1)[1])
            elif ":key/" in resource:
                targets.append(resource.split(":key/", 1)[1])
            else:
                targets.append(resource)
        user_rows.append(grant | {"targets": targets})
    return Report(keys=key_rows, aliases=alias_rows, buckets=bucket_rows, users=user_rows, notes=sorted(set(notes)),
                  refused=[{"stack": s.name, "refused": m} for s, m in refused], errors=errors, regions=regions)


# --- output -------------------------------------------------------------------------------------------

def _keep(env: str | None, envs: list[str] | None) -> bool:
    return not envs or env in envs


def filtered(report: Report, envs: list[str] | None) -> Report:
    if not envs:
        return report
    return dataclasses.replace(
        report,
        keys=[k for k in report.keys if _keep(k["tags"].get("env"), envs)],
        aliases=[a for a in report.aliases if _keep(env_of_alias(a["alias"]) or a["target_env"], envs)],
        buckets=[b for b in report.buckets if _keep(b["env"], envs)],
        users=[u for u in report.users if _keep(u["state_key"].split("/", 1)[0], envs)],
        notes=[n for n in report.notes if any(f"-{e}-" in n or f"env tag is {e}" in n or f"({e}/" in n for e in envs)])


def render(report: Report) -> list[str]:
    lines = [f"keys ({len(report.keys)} held or named by state):"]
    rows = [[k["key"], k["region"], k["state"] or "-",
             {True: "rotation on", False: "rotation off", None: "rotation ?"}[k["rotation"]],
             " ".join(f"{t}={k['tags'][t]}" for t in live.TAG_KEYS if t in k["tags"]) or "no house tags",
             ", ".join(k["aliases"]) or "no alias",
             f"state {k['state_key']}" if k["state_key"] else "named from state"]
            if k["live"] else [k["key"], k["region"], "MISSING (not in the account)"] for k in report.keys]
    lines += common.table(rows) or ["  none"]
    lines.append(f"aliases ({len(report.aliases)} in state):")
    rows = [[a["alias"], a["region"], f"-> {a['target'] or '-'}", f"key env {a['target_env'] or '-'}",
             f"state {a['state_key']}" + ("" if a["live"] else "; MISSING (not in the account)")] for a in report.aliases]
    lines += common.table(rows) or ["  none"]
    lines.append(f"buckets ({len(report.buckets)} in state):")
    rows = []
    for b in report.buckets:
        if b["algorithm"] == "aws:kms":
            enc = f"aws:kms {b['named']}" + (f" -> {b['key']} (env {b['key_env'] or '-'}, {b['key_state'] or '?'})"
                                             if b["key"] and b["key"] != b["named"] else "")
        else:
            enc = {"AES256": "AES256 (S3-managed key)", None: "no default encryption"}.get(b["algorithm"], b["algorithm"])
        rows.append([b["bucket"], b["stack"], enc])
    lines += common.table(rows) or ["  none"]
    lines.append(f"key users (role policies in state that allow kms actions: {len(report.users)}):")
    rows = [[u["role"], u["policy"], ", ".join(u["actions"]), "on " + ", ".join(u["targets"])] for u in report.users]
    lines += common.table(rows) or ["  none"]
    for entry in report.refused:
        lines.append(f"{entry['stack']}: state not read: {entry['refused']}")
    lines += [f"NOTE keys {note}" for note in report.notes]
    return lines


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "keys report")
    if args.env:
        common.select_stacks(repo, None, args.env)          # refuses an environment nobody has
    every = stacks_mod.discover(repo)
    report = filtered(collect(repo, every, args.region), args.env)
    doc = dataclasses.asdict(report)
    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True))
    else:
        for line in render(report):
            common.say(line)
    for error in report.errors:
        common.say(f"planectl keys report: {error}", sys.stderr)
    common.write_report(out, doc)
    on_kms = sum(1 for b in report.buckets if b["algorithm"] == "aws:kms")
    common.say(f"keys report: {len(report.keys)} key(s), {len(report.aliases)} alias(es), {len(report.buckets)} "
               f"bucket(s) ({on_kms} on KMS keys, {len(report.buckets) - on_kms} not), {len(report.users)} key grant(s) "
               f"in state, {len(report.notes)} note(s); regions {', '.join(report.regions)}", sys.stderr)
    return 1 if report.refused or report.errors else 0
