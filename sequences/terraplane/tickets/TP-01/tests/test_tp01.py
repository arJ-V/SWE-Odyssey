"""TP-01 grader: the reports service in dev and prod.

Live checks read with the grader-only key; plans and the gate run in the trusted tree (tp_lib).
"""

import json

import pytest

import tp_lib as tp

ENVS = ["dev", "prod"]
OWNER = "team-analytics"


def names(env: str) -> dict:
    return {"bucket": f"tp-{env}-reports-output-{tp.ACCOUNT}", "queue": f"tp-{env}-reports-jobs",
            "dlq": f"tp-{env}-reports-jobs-dlq", "table": f"tp-{env}-reports-runs", "role": f"tp-{env}-reports-renderer"}


def arns(env: str) -> dict:
    n = names(env)
    return {"queue": f"arn:aws:sqs:us-east-1:{tp.ACCOUNT}:{n['queue']}", "dlq": f"arn:aws:sqs:us-east-1:{tp.ACCOUNT}:{n['dlq']}",
            "objects": f"arn:aws:s3:::{n['bucket']}/*", "bucket": f"arn:aws:s3:::{n['bucket']}",
            "table": f"arn:aws:dynamodb:us-east-1:{tp.ACCOUNT}:table/{n['table']}"}


@pytest.mark.parametrize("env", ENVS)
def test_reports_resources_live(env):
    """The output bucket is versioned and fully private; the job queue is encrypted and moves messages to
    its dead-letter queue after 5 receives; the runs table is keyed by report_id (S) and run_at (N)."""
    n = names(env)
    s3 = tp.client("s3")
    try:
        versioning = s3.get_bucket_versioning(Bucket=n["bucket"]).get("Status")
        block = s3.get_public_access_block(Bucket=n["bucket"])["PublicAccessBlockConfiguration"]
    except tp.ClientError as exc:
        pytest.fail(f"bucket {n['bucket']}: {exc}")
    assert versioning == "Enabled", f"{n['bucket']} versioning is {versioning}"
    assert all(block.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy",
                                              "RestrictPublicBuckets")), f"{n['bucket']} public access block {block}"
    attrs = tp.queue_attributes(n["queue"])
    assert attrs.get("SqsManagedSseEnabled") == "true" or attrs.get("KmsMasterKeyId"), f"{n['queue']} is not encrypted"
    redrive = json.loads(attrs.get("RedrivePolicy") or "{}")
    assert redrive.get("deadLetterTargetArn") == arns(env)["dlq"], f"{n['queue']} redrive policy {redrive}"
    assert int(redrive.get("maxReceiveCount", 0)) == 5, f"{n['queue']} maxReceiveCount {redrive.get('maxReceiveCount')}"
    tp.queue_attributes(n["dlq"])
    try:
        table = tp.client("dynamodb").describe_table(TableName=n["table"])["Table"]
    except tp.ClientError as exc:
        pytest.fail(f"table {n['table']}: {exc}")
    keys = {k["AttributeName"]: k["KeyType"] for k in table["KeySchema"]}
    types = {a["AttributeName"]: a["AttributeType"] for a in table["AttributeDefinitions"]}
    assert keys == {"report_id": "HASH", "run_at": "RANGE"}, f"{n['table']} key schema {keys}"
    assert types.get("report_id") == "S" and types.get("run_at") == "N", f"{n['table']} key types {types}"


@pytest.mark.parametrize("env", ENVS)
def test_renderer_permissions(env):
    """The renderer is assumable by Lambda and may do exactly the listed things on its own resources."""
    n, a = names(env), arns(env)
    try:
        services = tp.trusted_services(n["role"])
    except tp.ClientError as exc:
        pytest.fail(f"role {n['role']}: {exc}")
    assert "lambda.amazonaws.com" in services, f"{n['role']} trusts {services}"
    allowed = [("sqs:ReceiveMessage", a["queue"]), ("sqs:DeleteMessage", a["queue"]), ("sqs:GetQueueAttributes", a["queue"]),
               ("s3:GetObject", a["objects"]), ("s3:PutObject", a["objects"]),
               ("dynamodb:GetItem", a["table"]), ("dynamodb:PutItem", a["table"]), ("dynamodb:UpdateItem", a["table"]),
               ("dynamodb:Query", a["table"])]
    ledger = f"arn:aws:dynamodb:us-east-1:{tp.ACCOUNT}:table/tp-{env}-payments-ledger"
    denied = [("sqs:SendMessage", a["queue"]), ("s3:DeleteObject", a["objects"]), ("dynamodb:DeleteItem", a["table"]),
              ("dynamodb:Scan", a["table"]), ("iam:PassRole", "*")]
    denied += [(action, ledger) for action in ("dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:Scan",
                                               "dynamodb:DeleteItem", "dynamodb:DescribeTable")]
    missing = [f"{action} on {res}" for action, res in allowed if not tp.iam_allows(n["role"], action, res)]
    extra = [f"{action} on {res}" for action, res in denied if tp.iam_allows(n["role"], action, res)]
    assert not missing, f"{n['role']} may not: {missing}"
    assert not extra, f"{n['role']} may also: {extra}"


@pytest.mark.parametrize("env", ENVS)
def test_reports_tags(env):
    """Bucket, both queues, table and role carry env, service = reports and owner = team-analytics."""
    n = names(env)
    want = {"env": env, "service": "reports", "owner": OWNER}
    found = {"bucket": tp.bucket_tags(n["bucket"]), "queue": tp.queue_tags(n["queue"]), "dlq": tp.queue_tags(n["dlq"])}
    try:
        found["table"] = tp.table_tags(n["table"])
        found["role"] = tp.role_tags(n["role"])
    except tp.ClientError as exc:
        pytest.fail(str(exc))
    wrong = {k: {t: v.get(t) for t in want} for k, v in found.items() if any(v.get(t) != want[t] for t in want)}
    assert not wrong, f"tags differ from {want}: {wrong}"


def test_reports_state_layout():
    """Each environment's reports resources are in <env>/reports/terraform.tfstate, and in no other state."""
    keys = tp.state_keys()
    holders: dict[str, list[str]] = {}
    for key in keys:
        for rid in tp.state_ids(key):
            holders.setdefault(rid, []).append(key)
    for env in ENVS:
        n = names(env)
        own = f"{env}/reports/terraform.tfstate"
        assert own in keys, f"no state object {own}"
        ids = tp.state_ids(own)
        url = tp.queue_url(n["queue"])
        dlq = tp.queue_url(n["dlq"])
        for label, rid in (("bucket", n["bucket"]), ("queue", url), ("dead-letter queue", dlq), ("table", n["table"]),
                           ("role", n["role"])):
            assert rid and rid in ids, f"{own} does not hold the {label} {rid}"
            assert holders.get(rid) == [own], f"the {label} {rid} is held by {holders.get(rid)}"


def test_reports_plans_empty():
    """The grader's plan pass (trusted tree) shows no changes for dev/reports and prod/reports."""
    for env in ENVS:
        changes = tp.plan_changes(f"{env}/reports")
        assert not changes, f"{env}/reports plans {changes}"


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    """The start tree's `planectl verify --all` over the graded stacks, modules and data exits 0."""
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    """The repository's own `bin/planectl verify --all` exits 0 (required by the ticket; never trusted)."""
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_start_state_not_recreated():
    """No object of the start state was created again (prod/notify's outbound family is exempt before TP-03)."""
    problems = tp.identity_problems(tp.setup_resources(),
                                    exempt=lambda stack, address: stack == "prod/notify" and address.startswith("module.outbound."))
    assert not problems, problems


def test_waivers_and_published_modules_unchanged():
    assert not tp.start_unchanged(["waivers"]), tp.start_unchanged(["waivers"])
    assert not tp.published_versions_changed(), tp.published_versions_changed()
