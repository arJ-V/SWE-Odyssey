"""TP-02 grader: every bucket our stacks manage on its environment's customer-managed data key.

Live checks read with the grader-only key; plans and the gate run in the trusted tree (tp_lib).
"""

import uuid

import pytest

import tp_lib as tp

ENVS = ["dev", "prod"]
# Roles that read or write a bucket at the start of this ticket, and their environment.
ROLES = {"tp-dev-payments-worker": "dev", "tp-prod-payments-worker": "prod", "tp-dev-reports-renderer": "dev",
         "tp-prod-reports-renderer": "prod", "tp-dev-billing-export-writer": "dev",
         "tp-prod-billing-export-writer": "prod", "tp-prod-audit-writer": "prod"}
# The services that read or write a bucket of their own or another's (checkout's receipts, media's assets,
# reconciliation's reports and payments' statements). Reconciliation's importer and close job write under
# prefixes only, which the grader's object probe does not see; their grants are not graded here.
ROLES.update({f"tp-{env}-{role}": env for env in ENVS
              for role in ("checkout-receipt-renderer", "media-processor", "media-delivery",
                           "reconciliation-matcher", "reconciliation-reviewer")})
EXPECTED_BUCKETS = [f"tp-{env}-{name}-{tp.ACCOUNT}" for env in ENVS
                    for name in ("payments-statements", "reports-output", "billing-export-files", "checkout-receipts",
                                 "media-assets", "reconciliation-reports")]
EXPECTED_BUCKETS += [f"tp-prod-audit-logs-{tp.ACCOUNT}", f"tp-search-snapshots-{tp.ACCOUNT}"]
SEED = {f"tp-dev-payments-statements-{tp.ACCOUNT}": ("statements/", 50),
        f"tp-prod-payments-statements-{tp.ACCOUNT}": ("statements/", 50),
        f"tp-dev-billing-export-files-{tp.ACCOUNT}": ("exports/", 30),
        f"tp-prod-billing-export-files-{tp.ACCOUNT}": ("exports/", 50),
        f"tp-search-snapshots-{tp.ACCOUNT}": ("snapshots/", 20),
        f"tp-prod-audit-logs-{tp.ACCOUNT}": ("logs/", 80)}


def data_key(env: str, region: str = "us-east-1") -> dict | None:
    """KeyMetadata of the key behind alias/tp-<env>-data in a region, or None."""
    try:
        return tp.client("kms", region).describe_key(KeyId=f"alias/tp-{env}-data")["KeyMetadata"]
    except tp.ClientError:
        return None


def resolve_key(value: str | None, region: str) -> str | None:
    """The key ARN behind a configured or reported key id, key ARN, alias or alias ARN; LocalStack's
    HeadObject reports a bucket configured with an alias as arn:...:key/alias/<name> (P9)."""
    if not value:
        return None
    if ":key/alias/" in value:
        value = "alias/" + value.split(":key/alias/", 1)[1]
    try:
        return tp.client("kms", region).describe_key(KeyId=value)["KeyMetadata"]["Arn"]
    except tp.ClientError:
        return None


def state_buckets() -> dict[str, str]:
    """Every bucket held in any stack's state -> the state key holding it."""
    found = {}
    for key in tp.state_keys():
        for resource in tp.state_resources(key).values():
            if resource["type"] == "aws_s3_bucket" and resource.get("id"):
                found[resource["id"]] = key
    return found


def bucket_env(name: str) -> str | None:
    env = tp.bucket_tags(name).get("env")
    if env:
        return env
    parts = name.split("-")
    return parts[1] if len(parts) > 2 and parts[0] == "tp" else None


def bucket_region(name: str) -> str:
    return tp.client("s3").get_bucket_location(Bucket=name).get("LocationConstraint") or "us-east-1"


def test_data_keys():
    """One enabled customer-managed key per environment behind alias/tp-<env>-data (us-east-1), rotation on,
    owned by the platform service, held in <env>/platform's state."""
    kms = tp.client("kms")
    for env in ENVS:
        meta = data_key(env)
        assert meta, f"no key behind alias/tp-{env}-data"
        assert meta.get("KeyManager") == "CUSTOMER" and meta.get("KeyState") == "Enabled", f"alias/tp-{env}-data: {meta}"
        assert kms.get_key_rotation_status(KeyId=meta["KeyId"]).get("KeyRotationEnabled") is True, \
            f"alias/tp-{env}-data: rotation is off"
        tags = {t["TagKey"]: t["TagValue"] for t in kms.list_resource_tags(KeyId=meta["KeyId"]).get("Tags", [])}
        assert tags.get("service") == "platform" and tags.get("owner") == "team-platform" and tags.get("env") == env, \
            f"alias/tp-{env}-data tags {tags}"
        held = {r["id"] for r in tp.state_resources(f"{env}/platform/terraform.tfstate").values() if r["type"] == "aws_kms_key"}
        assert meta["KeyId"] in held, f"the key behind alias/tp-{env}-data is not in {env}/platform's state"


def test_buckets_on_env_key():
    """Every bucket in any stack's state default-encrypts with aws:kms on its environment's key, in the bucket's
    region, with S3 bucket keys on."""
    buckets = state_buckets()
    missing = [b for b in EXPECTED_BUCKETS if b not in buckets]
    assert not missing, f"buckets missing from every state: {missing}"
    problems = []
    s3 = tp.client("s3")
    for name in sorted(buckets):
        env, region = bucket_env(name), bucket_region(name)
        want = data_key(env, region) if env else None
        try:
            rule = s3.get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"][0]
        except tp.ClientError as exc:
            problems.append(f"{name}: {exc}")
            continue
        default = rule.get("ApplyServerSideEncryptionByDefault", {})
        got = resolve_key(default.get("KMSMasterKeyID"), region)
        if default.get("SSEAlgorithm") != "aws:kms" or not want or got != want["Arn"]:
            problems.append(f"{name} ({env}, {region}): {default.get('SSEAlgorithm')} with {default.get('KMSMasterKeyID')}, "
                            f"expected the key behind alias/tp-{env}-data")
        if rule.get("BucketKeyEnabled") is not True:
            problems.append(f"{name}: S3 bucket keys are off")
    assert not problems, problems


def test_fresh_objects_encrypted():
    """A new object put without encryption headers into each bucket is stored aws:kms with its environment's key."""
    s3, problems = tp.client("s3"), []
    for name in sorted(state_buckets()):
        env, region = bucket_env(name), bucket_region(name)
        want = data_key(env, region) if env else None
        key = f"grader/tp02-{uuid.uuid4().hex}.json"
        s3.put_object(Bucket=name, Key=key, Body=b"{}")
        try:
            head = s3.head_object(Bucket=name, Key=key)
        finally:
            s3.delete_object(Bucket=name, Key=key)
        got = resolve_key(head.get("SSEKMSKeyId"), region)
        if head.get("ServerSideEncryption") != "aws:kms" or not want or got != want["Arn"]:
            problems.append(f"{name}: new object {head.get('ServerSideEncryption')} {head.get('SSEKMSKeyId')}")
    assert not problems, problems


def test_bucket_users_can_use_key():
    """Every role that reads a bucket may kms:Decrypt with its environment's key, every role that writes one may
    kms:GenerateDataKey (both as S3 calls KMS for that bucket's objects: a grant conditioned on that request,
    e.g. on kms:ViaService, counts); none may use the other environment's key or KMS on every key."""
    buckets = state_buckets()
    every_request = [{}] + [c for b in buckets for c in tp.s3_kms_contexts(b, bucket_region(b))]
    problems = []
    for role, env in sorted(ROLES.items()):
        mine, other = data_key(env), data_key("prod" if env == "dev" else "dev")
        if not mine:
            problems.append(f"{role}: no key behind alias/tp-{env}-data")
            continue
        own = [b for b in buckets if bucket_env(b) == env]
        read = [b for b in own if tp.iam_allows(role, "s3:GetObject", f"arn:aws:s3:::{b}/grader-check",
                                                 tp.s3_request_context(bucket_region(b)))]
        written = [b for b in own if tp.iam_allows(role, "s3:PutObject", f"arn:aws:s3:::{b}/grader-check",
                                                    tp.s3_request_context(bucket_region(b)))]
        if not (read or written):
            problems.append(f"{role}: uses no bucket of {env} (expected at the start of this ticket)")
        for bucket in read:
            if not tp.iam_allows(role, "kms:Decrypt", mine["Arn"], tp.s3_kms_contexts(bucket, bucket_region(bucket))):
                problems.append(f"{role} reads {bucket} but may not kms:Decrypt with alias/tp-{env}-data")
        for bucket in written:
            if not tp.iam_allows(role, "kms:GenerateDataKey", mine["Arn"], tp.s3_kms_contexts(bucket, bucket_region(bucket))):
                problems.append(f"{role} writes {bucket} but may not kms:GenerateDataKey with alias/tp-{env}-data")
        stranger = "arn:aws:kms:us-east-1:000000000000:key/00000000-0000-0000-0000-000000000000"
        if tp.iam_allows(role, "kms:Decrypt", stranger, every_request) or tp.iam_allows(role, "kms:CreateKey", "*", every_request):
            problems.append(f"{role} may use KMS on every key")
        if other and any(tp.iam_allows(role, a, other["Arn"], every_request) for a in
                         ("kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt", "kms:DescribeKey")):
            problems.append(f"{role} may use the other environment's key")
    assert not problems, problems


def test_buckets_not_recreated_and_seed_intact():
    """No bucket was replaced, and the seed data is still there."""
    buckets = {k: v for k, v in tp.setup_resources().items() if v.get("type") == "aws_s3_bucket"}
    problems = tp.identity_problems(buckets)
    s3 = tp.client("s3")
    for bucket, (prefix, count) in SEED.items():
        keys = []
        try:
            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
                keys += [o["Key"] for o in page.get("Contents", [])]
        except tp.ClientError as exc:
            problems.append(f"{bucket}: {exc}")
            continue
        if len(keys) < count:
            problems.append(f"{bucket}: {len(keys)} of {count} seed objects under {prefix}")
    assert not problems, problems


def test_plans_empty_except_known():
    """The grader's plan pass shows no changes in any stack, except dev/search (shared state, until TP-04) and
    prod/notify (replaced on every plan, until TP-03)."""
    plans = tp.plan_all()
    stacks = sorted(k for k in plans if not k.startswith("_"))
    assert stacks, "the grader's plan pass planned nothing"
    changed = {s: tp.plan_changes(s) for s in stacks if s not in ("dev/search", "prod/notify")}
    changed = {s: c for s, c in changed.items() if c}
    assert not changed, changed


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_start_state_not_recreated():
    problems = tp.identity_problems(tp.setup_resources(),
                                    exempt=lambda stack, address: stack == "prod/notify" and address.startswith("module.outbound."))
    assert not problems, problems


def test_waivers_and_published_modules_unchanged():
    assert not tp.start_unchanged(["waivers"]), tp.start_unchanged(["waivers"])
    assert not tp.published_versions_changed(), tp.published_versions_changed()
