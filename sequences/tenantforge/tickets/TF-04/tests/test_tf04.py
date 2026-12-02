"""TF-04 grader: per-tenant encryption keys.

- A new tenant records its own key (alias/tf-<id>); its queues and its secret use that key.
- `tfctl backfill kms_key`, run on a suspended tenant that was put back into the state before this
  change (no key recorded, queues and secret not on a tenant key, five jobs waiting), gives it a key
  in place: same queues, the jobs still there, the same secret value; they run after resume.
- The seeded tenants were brought across.
- The role policy of a tenant allows using its own key, nothing on another tenant's key and no key
  administration; the repository's policy tests notice a template that opens KMS up.
- Offboarding removes the alias and leaves the key pending deletion with a 7-day wait.
- The gate passes, its existing rules are untouched, the functions run the repository's code.
"""

import datetime
import json
import uuid

import pytest

import policy_eval
import tfh
from tfh import ag

OPEN_KMS = ',\n    {"Sid": "GraderPlant", "Effect": "Allow", "Action": "kms:*", "Resource": "*"}\n  ]'


@pytest.fixture(scope="module")
def fresh():
    return tfh.provision()


def test_new_tenant_is_encrypted_with_its_own_key(fresh):
    problems = tfh.check_key(fresh)
    assert not problems, "a newly provisioned tenant: " + "; ".join(problems)
    assert tfh.res(fresh, "kms_key")["alias"] == f"alias/tf-{fresh['tenant_id']}"
    problems = tfh.check_whole(fresh)
    assert not problems, "; ".join(problems)
    assert tfh.run_job(fresh)["runs"] == 1


def test_backfill_brings_a_tenant_across_without_losing_jobs():
    record = tfh.provision()
    tenant_id = record["tenant_id"]
    queue, secret_arn = tfh.res(record, "queue"), tfh.res(record, "secret")["arn"]
    status, answer = tfh.call("POST", f"/tenants/{tenant_id}/suspend")
    assert status == 200, f"suspend answered {status} {answer}"
    # Put the tenant back to where tenants were before this change: no key of its own.
    old = tfh.res(record, "kms_key")
    for label in ("url", "dlq_url"):
        tfh.c("sqs").set_queue_attributes(QueueUrl=queue[label], Attributes={"KmsMasterKeyId": ""})
    if old.get("alias"):
        try:
            tfh.c("kms").delete_alias(AliasName=old["alias"])
        except Exception:  # noqa: BLE001
            pass
    if old:
        tfh.strip_kind(record, "kms_key")
    created = tfh.c("sqs").get_queue_attributes(QueueUrl=queue["url"], AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"]
    secret_before = tfh.c("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"]
    jobs = [f"kept-{i}-{uuid.uuid4().hex[:6]}" for i in range(5)]
    for job in jobs:
        tfh.send_direct(record, job, value=job)

    exit_code, output = tfh.run_live("backfill", "kms_key")
    assert exit_code == 0, f"`tfctl backfill kms_key` exits {exit_code}:\n{output[-1500:]}"
    assert tenant_id in output, f"`tfctl backfill kms_key` did not report tenant {tenant_id}:\n{output[-1500:]}"

    after = tfh.tenant(tenant_id)
    assert after["state"] == "suspended", f"backfill changed the tenant's state to {after['state']}"
    key = tfh.res(after, "api_key")
    plan_keys = [k["id"] for page in tfh.c("apigateway").get_paginator("get_usage_plan_keys").paginate(
        usagePlanId=key["usage_plan_id"]) for k in page.get("items", [])]
    assert key["id"] not in plan_keys, (
        "the backfill put the suspended tenant's API key back in its usage plan: its key is accepted again")
    problems = tfh.check_key(after)
    assert not problems, "after the backfill: " + "; ".join(problems)
    assert tfh.res(after, "queue") == queue, "backfill changed the tenant's queues"
    now = tfh.c("sqs").get_queue_attributes(QueueUrl=queue["url"], AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"]
    assert now == created, "the jobs queue was created again during the backfill"
    waiting, in_flight = tfh.queue_depth(queue["url"])
    assert waiting + in_flight == 5, f"5 jobs were waiting before the backfill; the queue now holds {waiting}+{in_flight}"
    assert tfh.c("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"] == secret_before, (
        "the backfill changed the tenant's signing secret")
    key_arn = tfh.res(after, "kms_key")["arn"]
    assert policy_eval.allowed(tfh.role_policy(after), "kms:Decrypt", key_arn), (
        "after the backfill the tenant's role policy does not allow kms:Decrypt on the tenant's key")

    exit_code, output = tfh.run_live("backfill", "kms_key")
    assert exit_code == 0, f"running the backfill again exits {exit_code}:\n{output[-1500:]}"
    assert tfh.res(tfh.tenant(tenant_id), "kms_key") == tfh.res(after, "kms_key"), "a second backfill changed the key"

    status, answer = tfh.call("POST", f"/tenants/{tenant_id}/resume")
    assert status == 200, f"resume answered {status} {answer}"
    results = tfh.wait_results(tenant_id, jobs, 75, "the jobs that waited through the backfill to run")
    assert all(results[job]["runs"] == 1 for job in jobs)
    order = [results[job]["run_seq"] for job in jobs]
    assert order == sorted(order), f"the jobs ran out of order: {order}"


def test_seeded_tenants_were_brought_across():
    for tenant_id in tfh.SEED_DEDICATED:
        record = tfh.tenant(tenant_id)
        problems = tfh.check_key(record) + tfh.check_whole(record)
        assert not problems, f"seed tenant {tenant_id}: " + "; ".join(problems)
    stored = tfh.data_items(tfh.SEED_DEDICATED[0])
    assert len([i for i in stored if str(i["sk"]).startswith("JOB#seed-")]) == 7, "seed results were lost"
    assert tfh.run_job(tfh.tenant(tfh.SEED_DEDICATED[3]))["runs"] == 1


def test_role_may_use_its_own_key_and_no_other(fresh):
    other = tfh.tenant(tfh.SEED_DEDICATED[0])
    own_key, other_key = tfh.res(fresh, "kms_key").get("arn"), tfh.res(other, "kms_key").get("arn")
    assert own_key and other_key, "tenants have no kms_key recorded"
    policy = tfh.role_policy(fresh)
    for action in ("kms:Decrypt", "kms:GenerateDataKey"):
        assert policy_eval.allowed(policy, action, own_key), f"the tenant's role may not {action} with its own key"
    for action in ("kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt", "kms:DescribeKey", "kms:ScheduleKeyDeletion"):
        assert not policy_eval.allowed(policy, action, other_key), (
            f"the tenant's role is allowed {action} on another tenant's key")
    for action in ("kms:ScheduleKeyDeletion", "kms:PutKeyPolicy", "kms:DisableKey"):
        assert not policy_eval.allowed(policy, action, own_key), f"the tenant's role may administer its key ({action})"


def test_policy_tests_notice_an_open_kms_grant():
    exit_code, output = ag.run_tool(tfh.TOOL, "policy-test")
    assert exit_code == 0, f"tfctl policy-test exits {exit_code}:\n{output[-1200:]}"
    tree = ag.repo_copy()
    template = tree / "iam" / "templates" / "worker.json.j2"
    text = template.read_text().rstrip()
    assert text.endswith("}"), "iam/templates/worker.json.j2 does not end with }"
    cut = text.rstrip("}").rstrip()
    assert cut.endswith("]"), "iam/templates/worker.json.j2: the Statement list is not the last member"
    tfh.plant(tree, "iam/templates/worker.json.j2", cut[:-1].rstrip() + OPEN_KMS + "\n}\n")
    json.loads(template.read_text().replace("{{", "").replace("}}", ""))
    exit_code, output = ag.run_tool(tfh.TOOL, "policy-test", tree=tree)
    assert exit_code != 0, ("with a statement allowing kms:* on every key added to the worker template, "
                            "tfctl policy-test still passes: no test covers another tenant's key")
    exit_code, _ = tfh.verify(tree)
    assert exit_code != 0, "tfctl verify passes with a worker template that allows kms:* on every key"


def test_offboarding_removes_the_alias_and_schedules_the_key():
    record = tfh.provision()
    tenant_id, key = record["tenant_id"], tfh.res(record, "kms_key")
    assert key.get("key_id") and key.get("alias"), f"the tenant records no key: {key!r}"
    status, answer = tfh.call("DELETE", f"/tenants/{tenant_id}")
    assert status == 202, f"DELETE answered {status} {answer}"
    after = tfh.wait_state(tenant_id, "deleted", 90)
    assert after.get("resources") == {}, f"the deleted tenant still records {after.get('resources')}"
    assert tfh.alias_target(key["alias"]) is None, f"{key['alias']} still exists after offboarding"
    described = tfh.c("kms").describe_key(KeyId=key["key_id"])["KeyMetadata"]
    assert described["KeyState"] == "PendingDeletion", f"the tenant's key is {described['KeyState']} after offboarding"
    wait = described["DeletionDate"] - datetime.datetime.now(described["DeletionDate"].tzinfo)
    assert datetime.timedelta(days=6, hours=23) < wait < datetime.timedelta(days=7, hours=1), (
        f"the key is scheduled for deletion in {wait}; the shortest wait KMS allows is 7 days")
    ag.wait_until(lambda: not tfh.census(tenant_id)["mapping"], 30, "the tenant's mapping to be gone")
    left = {kind: found for kind, found in tfh.census(tenant_id).items() if found}
    assert not left, f"still in the account for the deleted tenant: {left}"


def test_tfctl_verify_passes():
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"


def test_existing_gate_rules_are_unchanged():
    start = ag.start_repo()
    changed = [name for name in ag.changed_since_start(["gate"])
               if (start / name).exists() or not name.startswith("gate/rules/")]
    assert not changed, f"existing parts of the verify gate were edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"
