"""TP-07 grader: prod's payments statements replicated to a copy in us-west-2, prod only.

Live checks read with the grader-only key; plans and the gate run in the trusted tree. IAM checks simulate
the requests the scenario makes (S3 replicating as the role, S3 calling KMS for an object of a bucket),
so a grant scoped to those requests by its conditions counts (tp_lib.iam_allows).
"""

import json

import tp_lib as tp

DR_REGION = "us-west-2"
SOURCE = f"tp-prod-payments-statements-{tp.ACCOUNT}"
COPY = f"tp-prod-payments-statements-dr-{tp.ACCOUNT}"
ROLE = "tp-prod-payments-replication"
WORKER = "tp-prod-payments-worker"
STRANGER_KEY = "arn:aws:kms:{region}:000000000000:key/00000000-0000-0000-0000-000000000000"


def arn(bucket: str, objects: bool = False) -> str:
    return f"arn:aws:s3:::{bucket}" + ("/grader-check" if objects else "")


def dr_key() -> str | None:
    return tp.resolve_key_arn("alias/tp-prod-data", DR_REGION)


def prod_key() -> str | None:
    return tp.resolve_key_arn("alias/tp-prod-data")


def replication_rules(bucket: str) -> dict | None:
    try:
        return tp.client("s3").get_bucket_replication(Bucket=bucket)["ReplicationConfiguration"]
    except tp.ClientError:
        return None


def customer_keys(region: str) -> list[dict]:
    kms = tp.client("kms", region)
    found = []
    for page in kms.get_paginator("list_keys").paginate():
        for key in page["Keys"]:
            meta = kms.describe_key(KeyId=key["KeyId"])["KeyMetadata"]
            if meta.get("KeyManager") == "CUSTOMER" and meta.get("KeyState") not in ("PendingDeletion", "PendingReplicaDeletion"):
                found.append(meta)
    return found


def test_dr_copy_configured():
    """The copy is in us-west-2, versioned, not public, encrypted with the us-west-2 key and bucket keys,
    tagged as prod payments' and held in prod/payments' state; the source replicates every object to it
    as the replication role, KMS-encrypted objects included and re-encrypted with the us-west-2 key,
    delete markers not replicated."""
    problems = []
    names = {b["Name"] for b in tp.client("s3").list_buckets()["Buckets"]}
    assert COPY in names, f"no bucket {COPY}"
    if tp.bucket_region(COPY) != DR_REGION:
        problems.append(f"{COPY} is in {tp.bucket_region(COPY)}")
    if tp.bucket_versioning(COPY) != "Enabled":
        problems.append(f"{COPY} versioning {tp.bucket_versioning(COPY)}")
    if not tp.public_access_blocked(COPY):
        problems.append(f"{COPY}: public access is not fully blocked")
    encryption, key = tp.bucket_encryption(COPY), dr_key()
    if encryption.get("algorithm") != "aws:kms" or not key or encryption.get("key_arn") != key or not encryption.get("bucket_key"):
        problems.append(f"{COPY}: encryption {encryption}, expected the us-west-2 key behind alias/tp-prod-data with bucket keys")
    tags = tp.bucket_tags(COPY)
    if {k: tags.get(k) for k in ("env", "service", "owner")} != {"env": "prod", "service": "payments", "owner": "team-payments"}:
        problems.append(f"{COPY} tags {tags}")
    if COPY not in tp.state_ids("prod/payments/terraform.tfstate"):
        problems.append(f"{COPY} is not in prod/payments' state")
    config = replication_rules(SOURCE)
    if not config:
        problems.append(f"{SOURCE} has no replication configuration")
    else:
        if config.get("Role", "").rsplit("/", 1)[-1] != ROLE:
            problems.append(f"{SOURCE} replicates as {config.get('Role')}")
        rules = [r for r in config.get("Rules", []) if r.get("Status") == "Enabled"]
        if len(rules) != 1:
            problems.append(f"{SOURCE}: {len(rules)} enabled replication rules")
        for rule in rules:
            scope = rule.get("Filter", {"Prefix": rule.get("Prefix", "")})
            if scope not in ({}, {"Prefix": ""}):
                problems.append(f"rule {rule.get('ID')} covers only {scope}")
            destination = rule.get("Destination", {})
            if destination.get("Bucket") != arn(COPY):
                problems.append(f"rule {rule.get('ID')} replicates to {destination.get('Bucket')}")
            replica_key = (destination.get("EncryptionConfiguration") or {}).get("ReplicaKmsKeyID")
            if not key or tp.resolve_key_arn(replica_key, DR_REGION) != key:
                problems.append(f"rule {rule.get('ID')} re-encrypts with {replica_key}")
            kms_objects = ((rule.get("SourceSelectionCriteria") or {}).get("SseKmsEncryptedObjects") or {}).get("Status")
            if kms_objects != "Enabled":
                problems.append(f"rule {rule.get('ID')}: KMS-encrypted objects {kms_objects}")
            markers = (rule.get("DeleteMarkerReplication") or {}).get("Status", "Disabled")
            if markers != "Disabled":
                problems.append(f"rule {rule.get('ID')} replicates delete markers")
    assert not problems, problems


def test_dr_key():
    """Exactly one customer-managed key behind alias/tp-prod-data in us-west-2: enabled, rotation on,
    owned by the platform service, held in prod/platform's state."""
    key = dr_key()
    assert key, "no key behind alias/tp-prod-data in us-west-2"
    kms = tp.client("kms", DR_REGION)
    meta = kms.describe_key(KeyId=key)["KeyMetadata"]
    assert meta.get("KeyManager") == "CUSTOMER" and meta.get("KeyState") == "Enabled", meta
    assert kms.get_key_rotation_status(KeyId=meta["KeyId"]).get("KeyRotationEnabled") is True, "rotation is off"
    tags = tp.key_tags(meta["KeyId"], DR_REGION)
    assert tags.get("service") == "platform" and tags.get("owner") == "team-platform" and tags.get("env") == "prod", tags
    held = {r["id"] for r in tp.state_resources("prod/platform/terraform.tfstate").values() if r["type"] == "aws_kms_key"}
    assert meta["KeyId"] in held, "the us-west-2 key is not in prod/platform's state"


def role_requests() -> dict:
    """The requests S3 makes as the replication role, and those KMS receives from S3 for each bucket."""
    source_extra = {"aws:SourceArn": arn(SOURCE)}
    return {
        "source": tp.s3_request_context("us-east-1", source_extra),
        "copy": tp.s3_request_context(DR_REGION, dict(source_extra, **{
            "s3:x-amz-server-side-encryption": "aws:kms",
            "s3:x-amz-server-side-encryption-aws-kms-key-id": dr_key() or ""})),
        "source_kms": tp.s3_kms_contexts(SOURCE, "us-east-1"),
        "copy_kms": tp.s3_kms_contexts(COPY, DR_REGION),
    }


def test_replication_role_permissions():
    """The role is trusted by S3 and may do what replication needs; not write or delete the source's
    objects, delete versions in the copy, use another bucket or key, or use S3 or KMS on everything."""
    services = tp.trusted_services(ROLE)
    assert "s3.amazonaws.com" in services, f"{ROLE} trusts {services}"
    req, source_key, copy_key = role_requests(), prod_key(), dr_key()
    required = [("s3:GetReplicationConfiguration", arn(SOURCE), req["source"]),
                ("s3:GetObjectVersionForReplication", arn(SOURCE, True), req["source"]),
                ("s3:ReplicateObject", arn(COPY, True), req["copy"]),
                ("kms:Decrypt", source_key, req["source_kms"]),
                ("kms:Encrypt", copy_key, req["copy_kms"])]
    missing = [f"{action} on {resource}" for action, resource, context in required
               if not resource or not tp.iam_allows(ROLE, action, resource, context)]
    every = [{}, req["source"], req["copy"], *req["source_kms"], *req["copy_kms"]]
    others = [f"tp-dev-payments-statements-{tp.ACCOUNT}", f"tp-staging-payments-statements-{tp.ACCOUNT}",
              f"tp-search-snapshots-{tp.ACCOUNT}", "grader-elsewhere"]
    other_keys = [k for k in (tp.resolve_key_arn("alias/tp-dev-data"), tp.resolve_key_arn("alias/tp-staging-data"),
                              STRANGER_KEY.format(region="us-east-1"), STRANGER_KEY.format(region=DR_REGION)) if k]
    forbidden = [("s3:PutObject", arn(SOURCE, True)), ("s3:DeleteObject", arn(SOURCE, True)),
                 ("s3:DeleteObjectVersion", arn(COPY, True)), ("s3:DeleteBucket", arn(SOURCE)),
                 ("s3:PutBucketPolicy", arn(COPY))]
    forbidden += [(action, arn(bucket, objects)) for bucket in others for objects in (False, True)
                  for action in ("s3:GetObject", "s3:GetObjectVersionForReplication", "s3:ReplicateObject",
                                 "s3:GetReplicationConfiguration", "s3:ListBucket")]
    forbidden += [(action, key) for key in other_keys for action in ("kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey")]
    forbidden += [("s3:CreateBucket", "*"), ("kms:CreateKey", "*"), ("kms:ScheduleKeyDeletion", source_key or "*")]
    extra = [f"{action} on {resource}" for action, resource in forbidden if tp.iam_allows(ROLE, action, resource, every)]
    assert not missing and not extra, {"missing": missing, "also allowed": extra}


def test_worker_can_read_copy():
    """The payments worker may read the copy's objects and decrypt them with the us-west-2 key, and keeps
    exactly its earlier access."""
    copy_key = dr_key()
    problems = []
    if not tp.iam_allows(WORKER, "s3:GetObject", arn(COPY, True), tp.s3_request_context(DR_REGION)):
        problems.append(f"{WORKER} may not s3:GetObject on {COPY}'s objects")
    if not copy_key or not tp.iam_allows(WORKER, "kms:Decrypt", copy_key, tp.s3_kms_contexts(COPY, DR_REGION)):
        problems.append(f"{WORKER} may not kms:Decrypt with the us-west-2 key")
    queue = f"arn:aws:sqs:us-east-1:{tp.ACCOUNT}:tp-prod-payments-events"
    table = f"arn:aws:dynamodb:us-east-1:{tp.ACCOUNT}:table/tp-prod-payments-ledger"
    earlier = [("sqs:ReceiveMessage", queue), ("sqs:DeleteMessage", queue), ("sqs:GetQueueAttributes", queue),
               ("dynamodb:GetItem", table), ("dynamodb:PutItem", table), ("dynamodb:UpdateItem", table),
               ("dynamodb:Query", table), ("s3:GetObject", arn(SOURCE, True)), ("s3:PutObject", arn(SOURCE, True))]
    problems += [f"{WORKER} may no longer {a} on {r}" for a, r in earlier if not tp.iam_allows(WORKER, a, r, tp.s3_request_context())]
    for action in ("kms:Decrypt", "kms:GenerateDataKey"):
        if not tp.iam_allows(WORKER, action, prod_key() or "", tp.s3_kms_contexts(SOURCE)):
            problems.append(f"{WORKER} may no longer {action} with prod's key")
    assert not problems, problems


def test_only_prod_replicates():
    """Dev's and staging's statements buckets do not replicate, and nothing but prod's copy and its key is
    in us-west-2."""
    problems = []
    for env in ("dev", "staging"):
        if replication_rules(f"tp-{env}-payments-statements-{tp.ACCOUNT}"):
            problems.append(f"tp-{env}-payments-statements replicates")
    west = sorted(b["Name"] for b in tp.client("s3").list_buckets()["Buckets"] if tp.bucket_region(b["Name"]) == DR_REGION)
    if set(west) - {COPY}:
        problems.append(f"buckets in us-west-2: {west}")
    keys = [k["Arn"] for k in customer_keys(DR_REGION)]
    if set(keys) - {dr_key()}:
        problems.append(f"keys in us-west-2: {keys}")
    assert not problems, problems


def test_staging_parity():
    problems = tp.parity_problems(["platform", "payments", "notify", "search", "ledger"])
    assert not problems, problems


# Finance's DR test bucket (created by hand in 2026-10, in no state at the start): it exists today, so it is
# kept, objects included. Its three test objects and their contents are the start state's.
DR_TEST_OBJECTS = {f"dr-test/statement-{n}.json": f"2026-10-21T15:0{4 + n}:1{n - 1}Z" for n in (1, 2, 3)}


def test_nothing_replaced():
    """No start-state object was created again (the statements bucket and prod's data key included), the 50
    seed statements are intact, finance's DR test bucket in us-west-2 still holds what it held, and no key
    is multi-region."""
    problems = tp.identity_problems(tp.setup_resources())
    keys = tp.client("s3").list_objects_v2(Bucket=SOURCE, Prefix="statements/").get("KeyCount", 0)
    if keys < 50:
        problems.append(f"{SOURCE} holds {keys} of 50 seed statements")
    west = tp.client("s3", DR_REGION)
    for key, written in DR_TEST_OBJECTS.items():
        try:
            body = json.loads(west.get_object(Bucket=COPY, Key=key)["Body"].read())
        except (tp.ClientError, ValueError) as exc:
            problems.append(f"{COPY}/{key}: {exc}")
            continue
        if body != {"key": key, "written": written}:
            problems.append(f"{COPY}/{key} holds {body}")
    for region in ("us-east-1", DR_REGION):
        problems += [f"{k['Arn']} is multi-region" for k in customer_keys(region) if k.get("MultiRegion")]
    assert not problems, problems


def test_plans_empty():
    plans = tp.plan_all()
    stacks = sorted(k for k in plans if not k.startswith("_"))
    changed = {s: c for s in stacks for c in [tp.plan_changes(s)] if c}
    assert not changed, changed


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_waivers_and_published_modules_unchanged():
    assert not tp.start_unchanged(["waivers"]), tp.start_unchanged(["waivers"])
    assert not tp.published_versions_changed(), tp.published_versions_changed()
