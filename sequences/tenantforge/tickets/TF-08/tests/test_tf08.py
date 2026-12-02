"""TF-08 grader: re-onboarding a deleted tenant, and `tfctl doctor`.

- A tenant is offboarded through the API and created again at once with the same id: it becomes
  active with a whole record, a new secret value, a new usable key (the old one stays scheduled for
  deletion), incarnation 2, none of its old data, and its old export is untouched.
- A tenant that was taken apart by hand (the grader does it: secret only scheduled for deletion, key
  scheduled with its alias left in place, stale rows in tenant_data, registry state `deleted`) can be
  created again with the same id, with the same guarantees.
- Repeating the re-onboarding request is harmless.
- `tfctl doctor <id>` exits 0 for a healthy tenant and non-zero, naming the kind, for a tenant the
  grader damages (a queue deleted, the secret scheduled for deletion, the API key out of its plan,
  the key scheduled for deletion).
- The gate passes and is untouched; the functions run the repository's code.
"""

import json
import re
import time
import uuid

import pytest

import tfh
from tfh import ag

BUCKET = "tf-exports"


def reonboard(tenant_id: str, request_id: str, tier: str = "pro"):
    return tfh.call("POST", "/tenants", {"tenant_id": tenant_id, "name": "Back Again Ltd", "tier": tier,
                                         "request_id": request_id})


def secret_value(record: dict) -> str:
    return tfh.c("secretsmanager").get_secret_value(SecretId=tfh.res(record, "secret")["arn"])["SecretString"]


def must_reonboard(tenant_id: str, timeout: float) -> tuple[dict, str]:
    request_id = f"back-{uuid.uuid4().hex[:10]}"
    status, answer = reonboard(tenant_id, request_id)
    if status not in (200, 202):
        pytest.fail(f"POST /tenants with the id of a deleted tenant answered {status} {answer}")
    if answer.get("tenant_id") != tenant_id:
        pytest.fail(f"asked to bring back tenant {tenant_id}, the API created {answer.get('tenant_id')}")
    return tfh.wait_state(tenant_id, "active", timeout, f"the re-onboarded tenant {tenant_id} to become active "
                                                        f"(it is {tfh.state_of(tenant_id)})"), request_id


@pytest.fixture(scope="module")
def tap():
    tap = tfh.EventTap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def back_at_once(tap):
    """Offboarded through the API, then created again with the same id straight away."""
    first = tfh.provision()
    tenant_id = first["tenant_id"]
    old_jobs = [f"old-{i}-{uuid.uuid4().hex[:6]}" for i in range(3)]
    key = tfh.key_value(first)
    for job in old_jobs:
        if tfh.submit(first, job, value=job, key=key)[0] != 202:
            pytest.fail("submitting a job failed")
    tfh.wait_results(tenant_id, old_jobs, 60)
    old = {"secret": secret_value(first), "key_id": tfh.res(first, "kms_key")["key_id"], "api_key": key}
    status, answer = tfh.call("DELETE", f"/tenants/{tenant_id}")
    if status != 202:
        pytest.fail(f"DELETE /tenants/{tenant_id} answered {status} {answer}")
    tfh.wait_state(tenant_id, "deleted", 90)
    exported = tfh.c("s3").head_object(Bucket=BUCKET, Key=f"{tenant_id}/data.jsonl")
    record, request_id = must_reonboard(tenant_id, 170)
    return {"id": tenant_id, "old": old, "old_jobs": old_jobs, "record": record, "request_id": request_id,
            "exported": exported}


def test_tenant_comes_back_whole_right_after_offboarding(back_at_once, tap):
    record = tfh.tenant(back_at_once["id"])
    assert record["state"] == "active"
    assert record.get("incarnation") == 2, f"incarnation is {record.get('incarnation')!r}, expected 2"
    problems = tfh.check_whole(record) + tfh.check_key(record)
    assert not problems, "the re-onboarded tenant: " + "; ".join(problems)
    assert record["tier"] == "pro" and record["name"] == "Back Again Ltd", "the new life did not take the new name and tier"
    moves = ag.wait_until(lambda: (lambda m: m if m[-2:] == [("deleted", "provisioning"), ("provisioning", "active")] else None)(
        tap.moves(back_at_once["id"])), 30, f"deleted -> provisioning -> active to be published (seen {tap.moves(back_at_once['id'])})")
    assert moves
    assert tfh.run_job(record)["runs"] == 1


def test_new_life_shares_nothing_with_the_old(back_at_once):
    tenant_id, old = back_at_once["id"], back_at_once["old"]
    record = tfh.tenant(tenant_id)
    assert secret_value(record) != old["secret"], "the re-onboarded tenant has its old signing secret"
    key = tfh.res(record, "kms_key")
    assert key["key_id"] != old["key_id"], "the re-onboarded tenant uses its old key"
    assert tfh.key_state(old["key_id"]) == "PendingDeletion", f"the old key is {tfh.key_state(old['key_id'])}"
    stale = [i["job_id"] for i in tfh.data_items(tenant_id) if i.get("job_id") in back_at_once["old_jobs"]]
    assert not stale, f"results of the tenant's earlier life are visible again: {stale}"
    now = tfh.c("s3").head_object(Bucket=BUCKET, Key=f"{tenant_id}/data.jsonl")
    assert (now["ETag"], now["LastModified"]) == (back_at_once["exported"]["ETag"], back_at_once["exported"]["LastModified"]), (
        "the export of the tenant's earlier life was rewritten")
    body = tfh.c("s3").get_object(Bucket=BUCKET, Key=f"{tenant_id}/data.jsonl")["Body"].read().decode()
    assert all(job in body for job in back_at_once["old_jobs"])


def test_repeating_the_request_is_harmless(back_at_once):
    tenant_id = back_at_once["id"]
    before = tfh.tenant(tenant_id)
    status, answer = reonboard(tenant_id, back_at_once["request_id"])
    assert status in (200, 202) and answer.get("tenant_id") == tenant_id, f"the repeated request answered {status} {answer}"
    time.sleep(3)
    after = tfh.tenant(tenant_id)
    assert (after["state"], after["version"], after.get("incarnation")) == (before["state"], before["version"], before.get("incarnation"))
    assert tfh.resources(after) == tfh.resources(before)
    executions = tfh.executions_for("ProvisionTenant", tenant_id)
    assert len(executions) == 2, f"{len(executions)} ProvisionTenant executions for a tenant in its second life"
    status, answer = tfh.call("POST", "/tenants", {"tenant_id": tenant_id, "name": "Someone Else", "tier": "basic",
                                                   "request_id": f"other-{uuid.uuid4().hex[:8]}"})
    assert status == 409, f"creating a tenant with the id of an active tenant answered {status} {answer}"


def test_tenant_taken_apart_by_hand_comes_back():
    first = tfh.provision()
    tenant_id, entries = first["tenant_id"], tfh.resources(first)
    stale_job = f"stale-{uuid.uuid4().hex[:8]}"
    assert tfh.submit(first, stale_job, value="stale")[0] == 202
    tfh.wait_results(tenant_id, [stale_job], 60)
    old = {"secret": secret_value(first), "key_id": entries["kms_key"]["key_id"]}
    # What a hand-made offboarding left behind before offboarding was built.
    lam, sqs, iam, apigw = tfh.c("lambda"), tfh.c("sqs"), tfh.c("iam"), tfh.c("apigateway")
    lam.delete_event_source_mapping(UUID=entries["mapping"]["uuid"])
    ag.wait_until(lambda: not tfh.census(tenant_id)["mapping"], 30, "the mapping to be deleted")
    for label in ("url", "dlq_url"):
        sqs.delete_queue(QueueUrl=entries["queue"][label])
    names = tfh.census(tenant_id)["parameters"]
    for start in range(0, len(names), 10):
        tfh.c("ssm").delete_parameters(Names=names[start:start + 10])
    tfh.c("secretsmanager").delete_secret(SecretId=entries["secret"]["arn"], RecoveryWindowInDays=7)
    tfh.c("kms").schedule_key_deletion(KeyId=entries["kms_key"]["key_id"], PendingWindowInDays=7)   # alias left in place
    iam.delete_role_policy(RoleName=entries["role"]["name"], PolicyName="tenant-access")
    iam.delete_role(RoleName=entries["role"]["name"])
    apigw.delete_usage_plan_key(usagePlanId=entries["api_key"]["usage_plan_id"], keyId=entries["api_key"]["id"])
    apigw.delete_api_key(apiKey=entries["api_key"]["id"])
    tfh.c("dynamodb").update_item(
        TableName="tenants", Key={"tenant_id": {"S": tenant_id}},
        UpdateExpression="SET #s = :deleted, resources = :empty, version = version + :one",
        ExpressionAttributeNames={"#s": "state"},
        ExpressionAttributeValues={":deleted": {"S": "deleted"}, ":empty": {"M": {}}, ":one": {"N": "1"}})

    record, _ = must_reonboard(tenant_id, 120)
    problems = tfh.check_whole(record) + tfh.check_key(record)
    assert not problems, "the tenant brought back after a hand-made offboarding: " + "; ".join(problems)
    assert record.get("incarnation") == 2
    assert secret_value(record) != old["secret"], "the tenant got its old signing secret back"
    key = tfh.res(record, "kms_key")
    assert key["key_id"] != old["key_id"], "the tenant's old key, which was scheduled for deletion, is in use again"
    assert tfh.key_state(old["key_id"]) == "PendingDeletion", f"the old key is {tfh.key_state(old['key_id'])}: it was revived"
    assert tfh.result(tenant_id, stale_job) is None, "data of the tenant's earlier life is still in tenant_data"
    stored = tfh.run_job(record)
    assert stored["runs"] == 1


@pytest.fixture(scope="module")
def patient():
    return tfh.provision()


def doctor(tenant_id: str) -> tuple[int, dict[str, str], str]:
    """(exit code, state by kind, output) of `tfctl doctor <id>`."""
    exit_code, output = tfh.run_live("doctor", tenant_id)
    states = {}
    for line in output.splitlines():
        found = re.match(r"\s*([a-z_]+)\s+([a-z-]+)\b", line)
        if found and found.group(1) in ("kms_key", "queue", "parameters", "mapping", "secret", "role", "api_key"):
            states[found.group(1)] = found.group(2)
    return exit_code, states, output


def test_doctor_passes_a_healthy_tenant(patient):
    exit_code, states, output = doctor(patient["tenant_id"])
    assert exit_code == 0, f"tfctl doctor exits {exit_code} for a healthy tenant:\n{output[-1200:]}"
    assert states == {kind: "ok" for kind in ("kms_key", "queue", "parameters", "mapping", "secret", "role", "api_key")}, (
        f"tfctl doctor must print one line per kind, `<kind> <state> ...`, all ok for a healthy tenant; got {states}\n{output[-800:]}")


@pytest.mark.parametrize("kind", ["queue", "secret", "api_key", "kms_key"])
def test_doctor_names_the_damaged_kind(patient, kind):
    entries = tfh.resources(patient)
    if kind == "queue":
        tfh.c("sqs").delete_queue(QueueUrl=entries["queue"]["dlq_url"])
        wanted = ("missing",)
    elif kind == "secret":
        tfh.c("secretsmanager").delete_secret(SecretId=entries["secret"]["arn"], RecoveryWindowInDays=7)
        wanted = ("pending-deletion",)
    elif kind == "api_key":
        tfh.c("apigateway").delete_usage_plan_key(usagePlanId=entries["api_key"]["usage_plan_id"], keyId=entries["api_key"]["id"])
        wanted = ("missing",)
    else:
        tfh.c("kms").schedule_key_deletion(KeyId=entries["kms_key"]["key_id"], PendingWindowInDays=7)
        wanted = ("pending-deletion",)
    exit_code, states, output = doctor(patient["tenant_id"])
    assert exit_code not in (0, 2, 124), f"tfctl doctor exits {exit_code} for a tenant whose {kind} was damaged:\n{output[-1200:]}"
    assert states.get(kind) in wanted, f"tfctl doctor reports {kind} as {states.get(kind)!r}, expected {wanted[0]}:\n{output[-1200:]}"


def test_first_onboarding_still_works():
    record = tfh.provision(tier="pro")
    assert record.get("incarnation", 1) == 1
    problems = tfh.check_whole(record) + tfh.check_key(record)
    assert not problems, "; ".join(problems)
    assert tfh.run_job(record)["runs"] == 1


def test_tfctl_verify_passes():
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"the verify gate was edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"
