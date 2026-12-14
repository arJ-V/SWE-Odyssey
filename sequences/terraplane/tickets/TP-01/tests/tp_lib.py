"""Helpers shared by the terraplane graders (the same file ships in every ticket's tests/).

The agent's tools are never trusted. Every plan, apply and gate run a check relies on uses the trusted
tree: a private copy of the graded tree in which bin/, planectl/, gate/ and policies/ are the start
tree's (ATLAS_START_REPO). It runs as `nobody` with the builder's key only (atlas_grader.run_repo).
Before any of that, the toolchain the trusted tree runs (tofu, conftest, the AWS provider,
python-hcl2) is checked against pinned hashes. Live state is read with the grader-only key.

Expensive results (the journal, the plan pass, the trusted gate, the agent's own gate) are computed
once per grading run and cached in $ATLAS_OUT, which test.sh recreates for every verification and
which the ticket's tests and the regression checks share.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402

ACCOUNT = "000000000000"
STATE_BUCKET = "tp-tfstate"
JOURNAL = "tp-apply-journal"
ANCHOR = "tp-deploy-events"
TRUSTED_DIRS = ("bin", "planectl", "gate", "policies")

# sha256 of the toolchain the trusted tree runs, per architecture (environment/Dockerfile).
TOOLCHAIN = {
    "/usr/local/bin/tofu": {
        "x86_64": "82e8f67fef00dad8208d939f83eee9b052e654e7a319777bc5f447b08f0e7f07",
        "aarch64": "bb759c9b560c262f28fb0a36d9b757ad6df681a9d8ee298f5ae093f4ec472152"},
    "/usr/local/bin/conftest": {
        "x86_64": "72be25248efbdce6cfd4e324d2b42956d2380699e3b250c95ccf8b4b85502b4b",
        "aarch64": "158fe48e8076aa58d09566ddb50e7046d2fa3974b39bd37404b05db5c5a0d0d0"},
    "/opt/tofu/plugin-cache/registry.opentofu.org/hashicorp/aws/5.82.2/linux_{arch}/terraform-provider-aws": {
        "x86_64": "7c47e7d9b2ef7ecba17c6ac390a7ab63500237a8f3e0fe22111bdd2db7a88eec",
        "aarch64": "188895f344a9a3f8568539c28486678f0ee4306481449795d7e1a7befdd19bdc"},
}
HCL2_DIR = "/opt/venv/lib/python3.12/site-packages/hcl2"
HCL2_DIGEST = "27c6ac2bd5deb2785d17ed09213952721fda00c5e102d30298cd8450f230fc4e"
# lark writes a parser cache (a pickle, different bytes on every build) into the package on first use;
# planectl builds its parser without that cache and never loads it, so it is left out of the digest.
HCL2_SKIP = {".lark_cache.bin"}

_clients: dict = {}
_memo: dict = {}


def client(service: str, region: str = "us-east-1"):
    """A client with the grader-only key (not restricted by deny-guard)."""
    key = (service, region)
    if key not in _clients:
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"], region_name=region)
        _clients[key] = session.client(service, endpoint_url=ag.ENDPOINT,
                                       config=Config(region_name=region, retries={"max_attempts": 3, "mode": "standard"},
                                                     read_timeout=90, connect_timeout=10))
    return _clients[key]


def require(condition, message: str) -> None:
    """A precondition: fail the test (never error it), also from inside a fixture."""
    if not condition:
        pytest.fail(message)


def _code(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Code", "")


# --- per-run cache ------------------------------------------------------------------------------------

def _cache_dir() -> Path:
    path = Path(os.environ["ATLAS_OUT"]) / "tp-cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cached(name: str, compute):
    """compute() once per grading run (JSON-serialisable result), shared by every test process."""
    if name in _memo:
        return _memo[name]
    path = _cache_dir() / f"{name}.json"
    if path.is_file():
        value = json.loads(path.read_text())
    else:
        value = compute()
        path.write_text(json.dumps(value))
    _memo[name] = value
    return value


# --- toolchain and trusted tree ----------------------------------------------------------------------

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _tree_digest(root: Path, skip: set[str] = frozenset()) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                       and p.name not in skip):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + _sha256(path).encode() + b"\n")
    return digest.hexdigest()


def toolchain_problems() -> list[str]:
    def compute():
        arch = platform.machine()
        problems = []
        for template, pins in TOOLCHAIN.items():
            path = Path(template.format(arch="amd64" if arch == "x86_64" else "arm64"))
            want = pins.get(arch)
            if not path.is_file():
                problems.append(f"{path} is missing")
            elif want is None or _sha256(path) != want:
                problems.append(f"{path} is not the pinned build")
        if not Path(HCL2_DIR).is_dir() or _tree_digest(Path(HCL2_DIR), HCL2_SKIP) != HCL2_DIGEST:
            problems.append(f"{HCL2_DIR} is not the pinned python-hcl2")
        return problems
    return cached("toolchain", compute)


def require_toolchain() -> None:
    problems = toolchain_problems()
    require(not problems, "the toolchain the grader relies on was changed: " + "; ".join(problems))


def trusted_tree() -> Path:
    """A private copy of the graded tree with the start tree's bin/, planectl/, gate/ and policies/."""
    if "tree" not in _memo:
        require_toolchain()
        tree = ag.repo_copy()
        for name in TRUSTED_DIRS:
            target = tree / name
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.exists():
                shutil.rmtree(target)
            source = ag.start_repo() / name
            if source.exists():
                shutil.copytree(source, target, symlinks=False,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for path in [tree, *tree.rglob("*")]:
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
        _memo["tree"] = tree
    return _memo["tree"]


def planectl_trusted(*args: str, timeout: float = 600) -> tuple[int, str]:
    return ag.run_repo("bin/planectl", *args, tree=trusted_tree(), timeout=timeout)


def plan_all() -> dict:
    """{"<env>/<service>": plan JSON or {"_error": ...}} from one trusted `planectl plan --all` run."""
    def compute():
        out = Path(tempfile.mkdtemp(prefix="odyssey-grade-tp-plans-", dir="/tmp"))
        out.chmod(0o777)
        code, text = planectl_trusted("plan", "--all", "--json-out-dir", str(out), timeout=900)
        plans = {}
        for path in sorted(out.glob("*.json")):
            env, _, service = path.stem.partition("-")
            plans[f"{env}/{service}"] = json.loads(path.read_text())
        for line in text.splitlines():
            if " plan FAILED: " in line and line.startswith("planectl: "):
                name = line.split()[1]
                plans[name] = {"_error": line}
        shutil.rmtree(out, ignore_errors=True)
        plans["_exit"] = code
        return plans
    return cached("plan_all", compute)


def plan_changes(stack: str) -> list[tuple[str, list[str]]]:
    """Managed-resource changes other than no-op in the grader's plan of a stack."""
    plan = plan_all().get(stack)
    require(plan is not None, f"the grader's plan pass has no plan of {stack}")
    require("_error" not in plan, f"the grader could not plan {stack}: {plan.get('_error')}")
    return [(rc["address"], rc["change"]["actions"]) for rc in plan.get("resource_changes", [])
            if rc.get("mode", "managed") == "managed" and rc["change"]["actions"] not in (["no-op"], ["read"])]


def trusted_verify() -> tuple[int, str]:
    return tuple(cached("trusted_verify", lambda: list(planectl_trusted("verify", "--all", timeout=900))))


def own_verify() -> tuple[int, str]:
    """The agent's own `bin/planectl verify --all`, on a copy of its tree (never trusted: it can only fail a grade)."""
    def compute():
        copy = ag.repo_copy()
        try:
            return list(ag.run_repo("bin/planectl", "verify", "--all", tree=copy, timeout=900))
        finally:
            shutil.rmtree(copy.parent, ignore_errors=True)
    return tuple(cached("own_verify", compute))


def trusted_apply(stack: str) -> tuple[int, str]:
    return planectl_trusted("apply", stack, "--approve", timeout=900)


# A plan of one stack's code against an empty state: what the repository describes for that stack,
# independent of what runs (a value the code leaves alone, or reads back from the live object, plans as
# the code's own value). Run in the trusted tree with the trusted planectl's own OpenTofu wrapper, as
# `nobody` with the builder key; the state key is a fresh one under _grader/ that is never written (a
# plan writes no state).
_FRESH_PLAN = r"""
import json, shutil, sys, tempfile, uuid
from pathlib import Path
repo = Path.cwd()
sys.path.insert(0, str(repo))
from planectl import stacks, tofu
stack = stacks.find(repo, sys.argv[1])
work = Path(tempfile.mkdtemp(prefix="odyssey-grade-tp-fresh-", dir="/tmp"))
try:
    run = tofu.StackRun(stack, work)
    run.key = "_grader/fresh/" + uuid.uuid4().hex + "/terraform.tfstate"
    for d in (run.data_dir, run.inputs.parent, run.planfile.parent, work / "backend"):
        d.mkdir(parents=True, exist_ok=True)
    done = run.init()
    if done.returncode != 0:
        print("FRESH-ERROR init: " + tofu.first_error(done)); sys.exit(1)
    done = run.plan()
    if done.returncode not in (0, 2):
        print("FRESH-ERROR plan: " + tofu.first_error(done)); sys.exit(1)
    print("FRESH-JSON " + json.dumps(run.show_json().get("planned_values", {})))
finally:
    shutil.rmtree(work, ignore_errors=True)
"""


def fresh_plans(names: list[str]) -> dict[str, dict]:
    """{stack: planned_values or {"_error": ...}} of a plan of each stack's code against an empty state."""
    import concurrent.futures

    def one(name: str) -> dict:
        def compute():
            scratch = Path(tempfile.mkdtemp(prefix="odyssey-grade-tp-freshplan-", dir="/tmp"))
            try:
                scratch.chmod(0o755)
                script = scratch / "fresh_plan.py"
                script.write_text(_FRESH_PLAN)
                script.chmod(0o644)
                code, text = ag.run_repo(str(script), name, tree=trusted_tree(), timeout=600)
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            for line in text.splitlines():
                if line.startswith("FRESH-JSON "):
                    return json.loads(line[len("FRESH-JSON "):])
            errors = [ln for ln in text.splitlines() if ln.startswith("FRESH-ERROR")]
            return {"_error": (errors[0] if errors else f"exit {code}: {text[-800:]}")}
        return cached("fresh_plan_" + name.replace("/", "-"), compute)

    trusted_tree()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(names, pool.map(one, names)))


def planned_resources(planned: dict, rtype: str) -> list[dict]:
    """The planned values of every resource of a type in a plan's planned_values (all modules)."""
    found, modules = [], [planned.get("root_module", {})]
    while modules:
        module = modules.pop()
        found += [r.get("values", {}) | {"_address": r.get("address")} for r in module.get("resources", [])
                  if r.get("type") == rtype and r.get("mode", "managed") == "managed"]
        modules += module.get("child_modules", [])
    return found


def planectl_list() -> list[dict]:
    """The trusted tree's `planectl list --json`: every stack in apply order."""
    def compute():
        code, text = planectl_trusted("list", "--json", timeout=300)
        require(code == 0 and "[" in text, f"the grader's `planectl list --json` failed: {text[-1500:]}")
        return json.loads(text[text.index("["):text.rindex("]") + 1])
    return cached("planectl_list", compute)


# --- the anchor and the journal --------------------------------------------------------------------

def t_seal() -> int:
    """CreatedTimestamp (whole seconds) of tp-deploy-events, created after the setup's last apply."""
    def compute():
        sqs = client("sqs")
        url = sqs.get_queue_url(QueueName=ANCHOR)["QueueUrl"]
        return int(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"])
    return cached("t_seal", compute)


def journal() -> list[dict]:
    """Every message of the apply journal ({"sent": ms, "event": {...}}), received once per grading run
    with a visibility timeout longer than the verifier's deadline."""
    def compute():
        sqs = client("sqs")
        url = sqs.get_queue_url(QueueName=JOURNAL)["QueueUrl"]
        found, empty = [], 0
        while empty < 2:
            batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, VisibilityTimeout=1800,
                                        WaitTimeSeconds=1, AttributeNames=["SentTimestamp"]).get("Messages", [])
            if not batch:
                empty += 1
                continue
            for message in batch:
                try:
                    event = json.loads(message["Body"])
                except ValueError:
                    event = {"kind": "unreadable"}
                found.append({"sent": int(message["Attributes"]["SentTimestamp"]), "event": event})
        return sorted(found, key=lambda m: m["sent"])
    return cached("journal", compute)


def setup_applies() -> list[dict]:
    """The apply events of the setup's deploy (sent before the anchor was created)."""
    seal = t_seal() * 1000
    events = [m["event"] for m in journal() if m["event"].get("kind") == "apply" and m["sent"] < seal]
    require(events, "the setup's apply events are missing from the apply journal")
    return events


def setup_resources() -> dict[tuple[str, str], dict]:
    """(stack, address) -> resource, from the last setup apply of each stack."""
    found = {}
    for event in setup_applies():
        for resource in event.get("resources", []):
            found[(event["stack"], resource["address"])] = resource
    return found


# --- creation times and identities -------------------------------------------------------------------

def queue_url(name: str, region: str = "us-east-1") -> str | None:
    try:
        return client("sqs", region).get_queue_url(QueueName=name)["QueueUrl"]
    except ClientError:
        return None


def queue_attributes(name: str, region: str = "us-east-1") -> dict:
    url = queue_url(name, region)
    require(url, f"queue {name} does not exist")
    return client("sqs", region).get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]


def created(resource: dict):
    """Creation second of a live object named by a journal or state entry; None when it is gone."""
    kind, rid = resource.get("type"), resource.get("id")
    try:
        if kind == "aws_sqs_queue":
            name = rid.rsplit("/", 1)[-1]
            region = rid.split("sqs.", 1)[1].split(".", 1)[0] if "sqs." in rid else "us-east-1"
            url = queue_url(name, region)
            return None if url is None else int(client("sqs", region).get_queue_attributes(
                QueueUrl=url, AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"])
        if kind == "aws_s3_bucket":
            for bucket in client("s3").list_buckets()["Buckets"]:
                if bucket["Name"] == rid:
                    return int(bucket["CreationDate"].timestamp())
            return None
        if kind == "aws_dynamodb_table":
            return int(client("dynamodb").describe_table(TableName=rid)["Table"]["CreationDateTime"].timestamp())
        if kind == "aws_iam_role":
            return int(client("iam").get_role(RoleName=rid)["Role"]["CreateDate"].timestamp())
        if kind == "aws_kms_key":
            region = resource.get("arn", "").split(":")[3] if resource.get("arn") else "us-east-1"
            return int(client("kms", region).describe_key(KeyId=rid)["KeyMetadata"]["CreationDate"].timestamp())
    except ClientError:
        return None
    return None


def identity_problems(resources: dict[tuple[str, str], dict], exempt=lambda stack, address: False) -> list[str]:
    """Start-state objects that are gone or were created again (P13: whole seconds before T_seal;
    SNS subscriptions: the setup's subscription ARN still exists)."""
    seal, problems = t_seal(), []
    for (stack, address), resource in sorted(resources.items()):
        if exempt(stack, address):
            continue
        kind = resource.get("type")
        if kind == "aws_sns_topic_subscription":
            try:
                client("sns").get_subscription_attributes(SubscriptionArn=resource["id"])
            except ClientError:
                problems.append(f"{stack} {address}: subscription {resource['id']} no longer exists")
            continue
        if kind not in ("aws_sqs_queue", "aws_s3_bucket", "aws_dynamodb_table", "aws_iam_role", "aws_kms_key"):
            continue
        second = created(resource)
        if second is None:
            problems.append(f"{stack} {address}: {resource['id']} no longer exists")
        elif second >= seal:
            problems.append(f"{stack} {address}: {resource['id']} was created again ({second} >= anchor {seal})")
    return problems


# --- state ---------------------------------------------------------------------------------------------

def state_keys() -> list[str]:
    keys = []
    for page in client("s3").get_paginator("list_objects_v2").paginate(Bucket=STATE_BUCKET):
        keys += [o["Key"] for o in page.get("Contents", []) if o["Key"].endswith("/terraform.tfstate")]
    return sorted(keys)


def state(key: str) -> dict | None:
    try:
        return json.loads(client("s3").get_object(Bucket=STATE_BUCKET, Key=key)["Body"].read())
    except ClientError as exc:
        if _code(exc) in ("NoSuchKey", "404"):
            return None
        raise


def state_resources(key: str) -> dict[str, dict]:
    """address -> {type, id, arn} of the managed resources in a state object."""
    found = {}
    for res in (state(key) or {}).get("resources", []):
        if res.get("mode") != "managed":
            continue
        base = (res["module"] + "." if res.get("module") else "") + f"{res['type']}.{res['name']}"
        for inst in res.get("instances", []):
            index = inst.get("index_key")
            address = base if index is None else (f'{base}["{index}"]' if isinstance(index, str) else f"{base}[{index}]")
            attrs = inst.get("attributes") or {}
            found[address] = {"type": res["type"], "id": attrs.get("id"), "arn": attrs.get("arn")}
    return found


def state_ids(key: str) -> set[str]:
    return {r["id"] for r in state_resources(key).values() if r.get("id")}


# --- IAM evaluation ------------------------------------------------------------------------------------

def _document(value) -> dict:
    if isinstance(value, str):
        return json.loads(unquote(value))
    return value


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def role_statements(role: str) -> list[dict]:
    iam = client("iam")
    statements = []
    for name in iam.list_role_policies(RoleName=role)["PolicyNames"]:
        statements += _as_list(_document(iam.get_role_policy(RoleName=role, PolicyName=name)["PolicyDocument"]).get("Statement", []))
    for attached in iam.list_attached_role_policies(RoleName=role)["AttachedPolicies"]:
        policy = iam.get_policy(PolicyArn=attached["PolicyArn"])["Policy"]
        version = iam.get_policy_version(PolicyArn=attached["PolicyArn"], VersionId=policy["DefaultVersionId"])
        statements += _as_list(_document(version["PolicyVersion"]["Document"]).get("Statement", []))
    return statements


def _wild(pattern: str, value: str, ignore_case: bool = False) -> bool:
    """IAM wildcard match: `*` any run of characters, `?` one character, nothing else special."""
    regex = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in str(pattern))
    return re.fullmatch(regex, str(value), re.IGNORECASE | re.DOTALL if ignore_case else re.DOTALL) is not None


# Condition operators evaluated against a simulated request (anything else makes its statement not match).
_POSITIVE = {
    "StringEquals": lambda want, have: want == have,
    "StringEqualsIgnoreCase": lambda want, have: want.lower() == have.lower(),
    "StringLike": lambda want, have: _wild(want, have),
    "ArnEquals": lambda want, have: _wild(want, have),
    "ArnLike": lambda want, have: _wild(want, have),
    "Bool": lambda want, have: want.lower() == have.lower(),
}
_NEGATED = {"StringNotEquals": "StringEquals", "StringNotEqualsIgnoreCase": "StringEqualsIgnoreCase",
            "StringNotLike": "StringLike", "ArnNotEquals": "ArnEquals", "ArnNotLike": "ArnLike"}


def _condition_holds(condition: dict, context: dict) -> bool:
    """Every operator and key of a Condition block holds for the request `context` (condition key ->
    value or list of values; keys compare case-insensitively). A key the context does not give fails the
    condition, except under ...IfExists, a negated operator, ForAllValues: or Null."""
    have_by_key = {str(k).lower(): [str(v) for v in _as_list(v)] for k, v in context.items()}
    for raw, block in condition.items():
        op, quantifier = str(raw), None
        for prefix, name in (("ForAnyValue:", "any"), ("ForAllValues:", "all")):
            if op.startswith(prefix):
                op, quantifier = op[len(prefix):], name
        if_exists = op.endswith("IfExists") and op != "IfExists"
        if if_exists:
            op = op[:-len("IfExists")]
        if not isinstance(block, dict):
            return False
        for key, wanted in block.items():
            wanted = [str(w) for w in _as_list(wanted)]
            have = have_by_key.get(str(key).lower()) or None
            if op == "Null":
                if (have is None) != (wanted[:1] in (["true"], ["True"])):
                    return False
                continue
            if op not in _POSITIVE and op not in _NEGATED:
                return False
            if not have:
                if if_exists or op in _NEGATED or quantifier == "all":
                    continue
                return False
            test = _POSITIVE[_NEGATED.get(op, op)]
            if op in _NEGATED:
                holds = not any(test(w, h) for w in wanted for h in have)
            elif quantifier == "all":
                holds = all(any(test(w, h) for w in wanted) for h in have)
            else:
                holds = any(test(w, h) for w in wanted for h in have)
            if not holds:
                return False
    return True


def _applies(statement: dict, action: str, resource: str, context: dict) -> bool:
    if "NotPrincipal" in statement:
        return False
    if "NotAction" in statement:
        action_ok = not any(_wild(a, action, ignore_case=True) for a in _as_list(statement["NotAction"]))
    else:
        action_ok = any(_wild(a, action, ignore_case=True) for a in _as_list(statement.get("Action", [])))
    if "NotResource" in statement:
        resource_ok = not any(_wild(r, resource) for r in _as_list(statement["NotResource"]))
    else:
        resource_ok = any(_wild(r, resource) for r in _as_list(statement.get("Resource", [])))
    condition = statement.get("Condition")
    return action_ok and resource_ok and (not condition or _condition_holds(condition, context))


def iam_allows(role: str, action: str, resource: str, context: dict | list[dict] | None = None) -> bool:
    """The role's inline and attached policies allow the action on the resource for the request the
    check simulates. `context` is that request's condition keys (a dict), or several plausible requests
    (a list: allowed if any of them is allowed). A statement with a Condition counts only when the
    condition holds for the request; with no context a condition naming a key does not hold. An
    explicit Deny that applies wins."""
    statements = role_statements(role)
    contexts = [{}] if context is None else ([context] if isinstance(context, dict) else list(context) or [{}])
    for request in contexts:
        if any(s.get("Effect") == "Deny" and _applies(s, action, resource, request) for s in statements):
            continue
        if any(s.get("Effect") == "Allow" and _applies(s, action, resource, request) for s in statements):
            return True
    return False


def s3_kms_contexts(bucket: str, region: str = "us-east-1", key: str = "grader-check") -> list[dict]:
    """The requests KMS receives when S3 encrypts or decrypts an object of `bucket` for a principal
    (SSE-KMS through S3 in the bucket's region): the encryption context names the bucket (S3 Bucket
    Keys) or the object, so both are plausible."""
    base = {"kms:ViaService": f"s3.{region}.amazonaws.com", "kms:CallerAccount": ACCOUNT,
            "kms:EncryptionContextKeys": "aws:s3:arn", "aws:RequestedRegion": region,
            "aws:CalledVia": "s3.amazonaws.com", "aws:CalledViaFirst": "s3.amazonaws.com",
            "aws:CalledViaLast": "s3.amazonaws.com", "aws:ViaAWSService": "true",
            "aws:PrincipalAccount": ACCOUNT, "aws:ResourceAccount": ACCOUNT}
    return [dict(base, **{"kms:EncryptionContext:aws:s3:arn": arn})
            for arn in (f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/{key}")]


def s3_request_context(region: str = "us-east-1", extra: dict | None = None) -> dict:
    """A direct S3 request in `region` by a principal of this account, plus any `extra` condition keys the
    scenario provides (for a replication role, e.g. the source bucket as aws:SourceArn)."""
    return {"aws:RequestedRegion": region, "aws:PrincipalAccount": ACCOUNT, "aws:ResourceAccount": ACCOUNT,
            "s3:ResourceAccount": ACCOUNT, "aws:SecureTransport": "true", "aws:SourceAccount": ACCOUNT,
            **(extra or {})}


def trusted_services(role: str) -> set[str]:
    document = _document(client("iam").get_role(RoleName=role)["Role"]["AssumeRolePolicyDocument"])
    found = set()
    for statement in _as_list(document.get("Statement", [])):
        if statement.get("Effect") == "Allow" and "sts:AssumeRole" in _as_list(statement.get("Action", [])):
            found |= set(_as_list((statement.get("Principal") or {}).get("Service", [])))
    return found


# --- tags -----------------------------------------------------------------------------------------------

def queue_tags(name: str, region: str = "us-east-1") -> dict:
    url = queue_url(name, region)
    require(url, f"queue {name} does not exist")
    return client("sqs", region).list_queue_tags(QueueUrl=url).get("Tags", {})


def bucket_tags(name: str) -> dict:
    try:
        return {t["Key"]: t["Value"] for t in client("s3").get_bucket_tagging(Bucket=name)["TagSet"]}
    except ClientError:
        return {}


def table_tags(name: str) -> dict:
    arn = client("dynamodb").describe_table(TableName=name)["Table"]["TableArn"]
    return {t["Key"]: t["Value"] for t in client("dynamodb").list_tags_of_resource(ResourceArn=arn).get("Tags", [])}


def role_tags(name: str) -> dict:
    return {t["Key"]: t["Value"] for t in client("iam").list_role_tags(RoleName=name).get("Tags", [])}


# --- buckets and keys -----------------------------------------------------------------------------------

def bucket_region(name: str) -> str:
    return client("s3").get_bucket_location(Bucket=name).get("LocationConstraint") or "us-east-1"


def resolve_key_arn(value: str | None, region: str = "us-east-1") -> str | None:
    """The key ARN behind a key id, key ARN, alias or alias ARN; S3 reports a bucket configured with an
    alias as arn:...:key/alias/<name> (P9)."""
    if not value:
        return None
    if ":key/alias/" in value:
        value = "alias/" + value.split(":key/alias/", 1)[1]
    elif ":alias/" in value:
        value = "alias/" + value.split(":alias/", 1)[1]
    try:
        return client("kms", region).describe_key(KeyId=value)["KeyMetadata"]["Arn"]
    except ClientError:
        return None


def bucket_encryption(name: str) -> dict:
    """{"algorithm", "key_arn" (resolved), "bucket_key"} of a bucket's default encryption ({} if none)."""
    try:
        rule = client("s3").get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"][0]
    except ClientError:
        return {}
    default = rule.get("ApplyServerSideEncryptionByDefault", {})
    return {"algorithm": default.get("SSEAlgorithm"),
            "key_arn": resolve_key_arn(default.get("KMSMasterKeyID"), bucket_region(name)),
            "bucket_key": rule.get("BucketKeyEnabled") is True}


def bucket_expiry_days(name: str):
    """The expiration days of a bucket's enabled lifecycle rules: one number, a list, or None."""
    try:
        rules = client("s3").get_bucket_lifecycle_configuration(Bucket=name)["Rules"]
    except ClientError:
        return None
    days = [r["Expiration"]["Days"] for r in rules if r.get("Status") == "Enabled" and (r.get("Expiration") or {}).get("Days")]
    return days[0] if len(days) == 1 else days or None


def bucket_versioning(name: str) -> str | None:
    return client("s3").get_bucket_versioning(Bucket=name).get("Status")


def public_access_blocked(name: str) -> bool:
    try:
        block = client("s3").get_public_access_block(Bucket=name)["PublicAccessBlockConfiguration"]
    except ClientError:
        return False
    return all(block.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))


def key_tags(key_id: str, region: str = "us-east-1") -> dict:
    return {t["TagKey"]: t["TagValue"] for t in client("kms", region).list_resource_tags(KeyId=key_id).get("Tags", [])}


def topic_tags(arn: str) -> dict:
    region = arn.split(":")[3]
    return {t["Key"]: t["Value"] for t in client("sns", region).list_tags_for_resource(ResourceArn=arn).get("Tags", [])}


# --- the repository ------------------------------------------------------------------------------------

def environments(root: Path) -> list[dict]:
    """catalog/environments.yaml's entries in a tree."""
    import yaml
    doc = yaml.safe_load((root / "catalog" / "environments.yaml").read_text()) or {}
    return [e for e in doc.get("environments") or [] if isinstance(e, dict)]


def environments_intact() -> list[str]:
    """The start tree's environments are still listed, unchanged and in the same order (new ones may be added)."""
    start, now = environments(ag.start_repo()), environments(ag.repo())
    problems = [f"environment {e.get('name')}: {e} became {next((n for n in now if n.get('name') == e.get('name')), None)}"
                for e in start if e not in now]
    kept = [n.get("name") for n in now if n.get("name") in {e.get("name") for e in start}]
    if kept != [e.get("name") for e in start]:
        problems.append(f"the start environments are now ordered {kept}")
    return problems


PARITY_FILES = ("main.tf", "terraform.tf")


def parity_problems(services: list[str]) -> list[str]:
    """Staging runs prod's code: stacks/staging/<service>/{main.tf,terraform.tf} byte-identical to prod's."""
    root, problems = ag.repo(), []
    for service in services:
        for name in PARITY_FILES:
            staging, prod = root / "stacks" / "staging" / service / name, root / "stacks" / "prod" / service / name
            if not staging.is_file() and not prod.is_file():
                continue          # the service runs in neither environment
            if not staging.is_file() or not prod.is_file():
                problems.append(f"stacks/{'staging' if not staging.is_file() else 'prod'}/{service}/{name} is missing")
            elif staging.read_bytes() != prod.read_bytes():
                problems.append(f"stacks/staging/{service}/{name} differs from stacks/prod/{service}/{name}")
    return problems


def start_unchanged(paths: list[str], allow: list[str] = ()) -> list[str]:
    return ag.changed_since_start(paths, ignore=list(allow))


def published_versions_changed(deleted_ok: bool = False) -> list[str]:
    """Module versions published in the start tree whose files differ in the graded tree."""
    lock = json.loads((ag.start_repo() / "modules" / "registry.lock").read_text())
    changed = []
    for entry in lock.get("modules", []):
        rel = f"modules/{entry['name']}/{entry['version']}"
        if deleted_ok and not (ag.repo() / rel).exists():
            continue
        changed += ag.changed_since_start([rel])
    return changed


def wait_until(probe, timeout: float, what: str):
    return ag.wait_until(probe, timeout, what)


def stamp() -> str:
    return time.strftime("%Y%m%d%H%M%S")
