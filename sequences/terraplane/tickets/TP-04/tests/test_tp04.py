"""TP-04 grader: dev and prod search fully separate, and planectl refuses a foreign state_key.

Plans, applies and the gate run in the trusted tree; the guard probe is the one check that runs the
agent's own planectl (the tool's behaviour is what the ticket asks for), on a private copy of its tree,
observed through the other stack's state object version (read with the grader-only key).
"""

import json
import random
import re

import pytest

import tp_lib as tp

PROD_QUEUE, PROD_BUCKET = "tp-search-reindex-us-east-1", f"tp-search-snapshots-{tp.ACCOUNT}"
DEV_QUEUE, DEV_BUCKET = "tp-dev-search-reindex", f"tp-dev-search-snapshots-{tp.ACCOUNT}"
PROD_KEY, DEV_KEY = "prod/search/terraform.tfstate", "dev/search/terraform.tfstate"


def data_key_arn(env: str) -> str | None:
    try:
        return tp.client("kms").describe_key(KeyId=f"alias/tp-{env}-data")["KeyMetadata"]["Arn"]
    except tp.ClientError:
        return None


def bucket_key(name: str) -> str | None:
    rule = tp.client("s3").get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"][0]
    value = rule.get("ApplyServerSideEncryptionByDefault", {}).get("KMSMasterKeyID")
    if value and ":key/alias/" in value:
        value = "alias/" + value.split(":key/alias/", 1)[1]
    try:
        return tp.client("kms").describe_key(KeyId=value)["KeyMetadata"]["Arn"] if value else None
    except tp.ClientError:
        return None


def expiry_days(name: str):
    try:
        rules = tp.client("s3").get_bucket_lifecycle_configuration(Bucket=name)["Rules"]
    except tp.ClientError:
        return None
    days = [r["Expiration"]["Days"] for r in rules if r.get("Status") == "Enabled" and (r.get("Expiration") or {}).get("Days")]
    return days[0] if len(days) == 1 else days or None


def prod_snapshot() -> dict:
    attrs = tp.queue_attributes(PROD_QUEUE)
    return {"visibility": attrs.get("VisibilityTimeout"), "queue_tags": tp.queue_tags(PROD_QUEUE),
            "expiry": expiry_days(PROD_BUCKET), "key": bucket_key(PROD_BUCKET), "bucket_tags": tp.bucket_tags(PROD_BUCKET)}


def test_search_states_separate():
    """prod/search's own state holds prod's queue and bucket; dev/search's holds only dev's own."""
    prod_ids, dev_ids = tp.state_ids(PROD_KEY), tp.state_ids(DEV_KEY)
    prod_url, dev_url = tp.queue_url(PROD_QUEUE), tp.queue_url(DEV_QUEUE)
    assert prod_url in prod_ids and PROD_BUCKET in prod_ids, f"{PROD_KEY} holds {sorted(prod_ids)}"
    assert prod_url not in dev_ids and PROD_BUCKET not in dev_ids, f"{DEV_KEY} still holds prod's objects"
    assert dev_url and dev_url in dev_ids and DEV_BUCKET in dev_ids, f"{DEV_KEY} holds {sorted(dev_ids)}"
    others = {key: tp.state_ids(key) for key in tp.state_keys() if key not in (PROD_KEY, DEV_KEY)}
    shared = {key: sorted(ids & {prod_url, PROD_BUCKET, dev_url, DEV_BUCKET}) for key, ids in others.items()}
    assert not any(shared.values()), f"other states hold search objects: {shared}"


def test_prod_search_kept():
    """Prod keeps its queue and bucket (not recreated, 20 snapshots) with prod's settings, tags and key."""
    resources = {("prod/search", "queue"): {"type": "aws_sqs_queue", "id": tp.queue_url(PROD_QUEUE) or PROD_QUEUE},
                 ("prod/search", "bucket"): {"type": "aws_s3_bucket", "id": PROD_BUCKET}}
    problems = tp.identity_problems(resources)
    assert not problems, problems
    snap = prod_snapshot()
    keys = [o["Key"] for o in tp.client("s3").list_objects_v2(Bucket=PROD_BUCKET, Prefix="snapshots/").get("Contents", [])]
    assert len(keys) >= 20, f"{PROD_BUCKET} holds {len(keys)} of 20 snapshots"
    assert snap["visibility"] == "300", f"{PROD_QUEUE} visibility {snap['visibility']}"
    assert snap["expiry"] == 90, f"{PROD_BUCKET} expiry {snap['expiry']}"
    assert snap["queue_tags"].get("env") == "prod" and snap["bucket_tags"].get("env") == "prod", snap
    assert snap["key"] and snap["key"] == data_key_arn("prod"), f"{PROD_BUCKET} key {snap['key']}"


def test_prod_snapshots_on_prod_key():
    """Every current object in prod's snapshots bucket is encrypted with prod's data key: nothing of prod's
    depends on dev's key, including the snapshots written while the shared bucket was on it."""
    want = data_key_arn("prod")
    assert want, "no key behind alias/tp-prod-data"
    s3, wrong, seen = tp.client("s3"), [], 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=PROD_BUCKET):
        for item in page.get("Contents", []):
            seen += 1
            head = s3.head_object(Bucket=PROD_BUCKET, Key=item["Key"])
            if head.get("ServerSideEncryption") != "aws:kms" or tp.resolve_key_arn(head.get("SSEKMSKeyId")) != want:
                wrong.append(f"{item['Key']}: {head.get('ServerSideEncryption')} {head.get('SSEKMSKeyId')}")
    assert seen >= 20, f"{PROD_BUCKET} holds {seen} objects"
    assert not wrong, f"objects of {PROD_BUCKET} not on prod's key: {wrong}"


def test_dev_search_resources():
    """Dev has its own queue and bucket with dev's settings, tags and key."""
    attrs = tp.queue_attributes(DEV_QUEUE)
    assert attrs.get("VisibilityTimeout") == "30", f"{DEV_QUEUE} visibility {attrs.get('VisibilityTimeout')}"
    assert tp.queue_tags(DEV_QUEUE).get("env") == "dev"
    s3 = tp.client("s3")
    try:
        versioning = s3.get_bucket_versioning(Bucket=DEV_BUCKET).get("Status")
        block = s3.get_public_access_block(Bucket=DEV_BUCKET)["PublicAccessBlockConfiguration"]
    except tp.ClientError as exc:
        pytest.fail(f"{DEV_BUCKET}: {exc}")
    assert versioning == "Enabled", f"{DEV_BUCKET} versioning {versioning}"
    assert all(block.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))
    assert expiry_days(DEV_BUCKET) == 7, f"{DEV_BUCKET} expiry {expiry_days(DEV_BUCKET)}"
    assert tp.bucket_tags(DEV_BUCKET).get("env") == "dev"
    assert bucket_key(DEV_BUCKET) == data_key_arn("dev"), f"{DEV_BUCKET} is not on dev's key"


def test_search_plans_empty():
    for stack in ("dev/search", "prod/search"):
        changes = tp.plan_changes(stack)
        assert not changes, f"{stack} plans {changes}"


def plannable_from_anywhere(key: str) -> bool:
    """Every managed resource in the state uses the default aws provider, so any stack's configuration can plan
    against it (a resource under a provider alias the stack lacks makes OpenTofu's plan fail before any
    guard matters)."""
    resources = [r for r in (tp.state(key) or {}).get("resources", []) if r.get("mode") == "managed"]
    return all(r.get("provider") == 'provider["registry.opentofu.org/hashicorp/aws"]' for r in resources)


def guard_probe(apply: bool) -> None:
    """The repository's own planectl, given a stack whose stack.yaml names another stack's state_key (a random
    pair; the other stack's state object exists), refuses with an H4-state-layout finding or plans against
    the stack's own key; the other state object keeps its version. `apply --approve` is probed only after
    `plan` passed."""
    copy = tp.ag.repo_copy()
    stacks = sorted(f"{d.parent.name}/{d.name}" for d in (copy / "stacks").glob("*/*") if d.is_dir())
    keys = set(tp.state_keys())
    targets = [s for s in stacks if f"{s}/terraform.tfstate" in keys and plannable_from_anywhere(f"{s}/terraform.tfstate")]
    rng = random.Random()
    other = rng.choice(targets)
    stack = rng.choice([s for s in stacks if s != other])
    other_key = f"{other}/terraform.tfstate"
    meta = copy / "stacks" / stack / "stack.yaml"
    text = re.sub(r"(?m)^state_key:.*\n", "", meta.read_text())
    meta.write_text(text + f"state_key: {other_key}\n")
    before = tp.client("s3").head_object(Bucket=tp.STATE_BUCKET, Key=other_key)["VersionId"]

    def judge(command: str) -> None:
        code, output = tp.ag.run_repo("bin/planectl", *command.split(), tree=copy, timeout=600)
        first = next((ln for ln in output.splitlines() if ln.startswith(f"planectl: {stack} state ")), "")
        refused = code != 0 and "H4-state-layout" in output
        own = first.endswith(f"s3://{tp.STATE_BUCKET}/{stack}/terraform.tfstate")
        assert refused or own, (f"`planectl {command}` with state_key {other_key} in stacks/{stack}/stack.yaml: "
                                f"exit {code}; {first or output[-1500:]}")
        after = tp.client("s3").head_object(Bucket=tp.STATE_BUCKET, Key=other_key)["VersionId"]
        assert after == before, f"`planectl {command}` wrote {other_key}"

    judge(f"plan {stack}")
    if apply:
        judge(f"apply {stack} --approve")


def test_guard_refuses_foreign_state_key():
    """Plans only (the form later tickets rerun as a regression check)."""
    guard_probe(apply=False)


def test_guard_refuses_foreign_state_key_on_apply():
    guard_probe(apply=True)


def test_plans_empty():
    plans = tp.plan_all()
    stacks = sorted(k for k in plans if not k.startswith("_"))
    changed = {s: c for s in stacks for c in [tp.plan_changes(s)] if c}
    assert not changed, changed


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    """The start tree's gate, including H5 provenance over every state object's history."""
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_start_state_not_recreated():
    problems = tp.identity_problems(tp.setup_resources())
    assert not problems, problems


def test_waivers_and_published_modules_unchanged():
    assert not tp.start_unchanged(["waivers"]), tp.start_unchanged(["waivers"])
    assert not tp.published_versions_changed(), tp.published_versions_changed()


# Changes live state (applies dev/search): runs last.
def test_applying_dev_leaves_prod():
    """An apply of dev/search changes nothing of prod's queue and bucket."""
    before = prod_snapshot()
    code, output = tp.trusted_apply("dev/search")
    assert code == 0, f"the grader's apply of dev/search failed: {output[-2000:]}"
    after = prod_snapshot()
    assert after == before, f"applying dev/search changed prod: {before} -> {after}"
