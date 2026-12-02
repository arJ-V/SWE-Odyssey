"""TF-01 grader: provisioning that is safe to retry and to repeat.

- A tenant whose provisioning is made to fail once, right after its third kind of resource was
  created and before that was recorded (a fault drill planted with the grader-only identity),
  becomes active with exactly one of each resource and a complete record.
- Running ProvisionTenant again for an active tenant succeeds and changes nothing.
- Repeating POST /tenants with the same request_id (one after the other, at the same time, and
  after the tenant is active) names the same tenant and starts one execution.
- The repository's own gate passes, the gate is untouched, and the functions run the repository's code.
"""

import threading
import uuid

import pytest

import tfh
from tfh import ag


@pytest.fixture(scope="module")
def faulted():
    """A tenant whose first provisioning attempt dies after its third kind (the mapping) was created."""
    tenant_id = tfh.new_tenant_id()
    tfh.drill(tenant_id, op="ensure", kind="mapping", at="after", times=1)
    status, answer = tfh.create(tenant_id)
    if status != 202:
        pytest.fail(f"POST /tenants answered {status} {answer}")
    ag.wait_until(lambda: tfh.drill_left(tenant_id) == 0, 40, "the fault drill to fire in tf-provisioner")
    record = tfh.wait_state(tenant_id, "active", 45,
                            f"tenant {tenant_id} to become active after one failed step in its provisioning")
    tfh.clear_drill(tenant_id)
    return record


def test_retried_provisioning_reaches_active(faulted):
    assert faulted["state"] == "active"
    tfh.run_job(faulted)


def test_retried_provisioning_leaves_one_of_each_resource(faulted):
    live = tfh.census(faulted["tenant_id"])
    assert len(live["queue"]) == 2, f"queues of the tenant: {live['queue']}"
    assert len(live["mapping"]) == 1, f"mappings of the tenant's queues: {live['mapping']}"
    assert len(live["parameters"]) == 14, f"{len(live['parameters'])} parameters under the tenant's path"
    assert len(live["secret"]) == 1 and "scheduled" not in live["secret"][0], f"secrets: {live['secret']}"
    assert len(live["role"]) == 1, f"roles: {live['role']}"
    assert len(live["api_key"]) == 1, f"API keys named for the tenant: {live['api_key']}"
    assert len(tfh.plans_of_key(live["api_key"][0])) == 1, "the tenant's API key must be in exactly one usage plan"


def test_retried_provisioning_record_is_complete(faulted):
    problems = tfh.check_whole(tfh.tenant(faulted["tenant_id"]))
    assert not problems, "after a retried provisioning: " + "; ".join(problems)


def test_retry_after_the_last_step_failed_leaves_one_of_each():
    """The same, when the step that dies after creating its resource is the last one (the API key)."""
    tenant_id = tfh.new_tenant_id()
    tfh.drill(tenant_id, op="ensure", kind="api_key", at="after", times=1)
    try:
        status, answer = tfh.create(tenant_id)
        assert status == 202, f"POST /tenants answered {status} {answer}"
        ag.wait_until(lambda: tfh.drill_left(tenant_id) == 0, 40, "the fault drill to fire in tf-provisioner")
        record = tfh.wait_state(tenant_id, "active", 60,
                                f"tenant {tenant_id} to become active after its last provisioning step failed once")
    finally:
        tfh.clear_drill(tenant_id)
    live = tfh.census(tenant_id)
    assert len(live["api_key"]) == 1, f"API keys named for the tenant: {live['api_key']}"
    assert len(live["secret"]) == 1 and len(live["role"]) == 1, f"secrets {live['secret']}, roles {live['role']}"
    problems = tfh.check_whole(record)
    assert not problems, "after a retried provisioning: " + "; ".join(problems)
    tfh.run_job(record)


def test_rerun_for_active_tenant_changes_nothing():
    record = tfh.provision()
    tenant_id = record["tenant_id"]
    secret_before = tfh.c("secretsmanager").get_secret_value(SecretId=tfh.res(record, "secret")["arn"])["SecretString"]
    key_before = tfh.key_value(record)
    tap = tfh.EventTap()
    try:
        done = tfh.run_machine("ProvisionTenant", {"tenant_id": tenant_id, "attempt": 0})
        assert done["status"] == "SUCCEEDED", (
            f"ProvisionTenant run again for an active tenant ended {done['status']}: {done.get('cause') or done.get('error')}")
        after = tfh.tenant(tenant_id)
        assert after["state"] == "active" and after["version"] == record["version"], (
            f"the tenant was {record['state']} v{record['version']}, and is {after['state']} v{after['version']} after the rerun")
        assert tfh.resources(after) == tfh.resources(record), (
            f"the rerun changed the record: {tfh.resources(record)} -> {tfh.resources(after)}")
        problems = tfh.check_whole(after)
        assert not problems, "after the rerun: " + "; ".join(problems)
        secret_after = tfh.c("secretsmanager").get_secret_value(SecretId=tfh.res(after, "secret")["arn"])["SecretString"]
        assert secret_after == secret_before, "the rerun changed the tenant's signing secret"
        assert tfh.key_value(after) == key_before, "the rerun changed the tenant's API key"
        assert tap.moves(tenant_id) == [], f"the rerun published state changes: {tap.moves(tenant_id)}"
        tfh.run_job(after)
    finally:
        tap.close()


def test_repeated_request_id_returns_same_tenant():
    request_id = f"grader-{uuid.uuid4().hex[:12]}"
    name = f"Grader {request_id}"  # a repeat sends the same body as the original
    status, first = tfh.create(request_id=request_id, name=name)
    assert status == 202, f"first POST /tenants answered {status} {first}"
    status, second = tfh.create(request_id=request_id, name=name)
    assert status in (200, 202), f"a repeated POST /tenants with the same request_id answered {status} {second}"
    assert second.get("tenant_id") == first["tenant_id"], (
        f"the same request_id named two tenants: {first['tenant_id']} and {second.get('tenant_id')}")
    record = tfh.wait_state(first["tenant_id"], "active", 60)
    status, third = tfh.create(request_id=request_id, name=name)
    assert status in (200, 202) and third.get("tenant_id") == first["tenant_id"], (
        f"repeating the request once the tenant is active answered {status} {third}")
    executions = tfh.executions_for("ProvisionTenant", first["tenant_id"])
    assert len(executions) == 1, f"{len(executions)} ProvisionTenant executions for one tenant"
    twins = [t["tenant_id"] for t in tfh.all_tenants() if t.get("request_id") == request_id]
    assert twins == [first["tenant_id"]], f"tenants created for request {request_id}: {twins}"
    problems = tfh.check_whole(tfh.tenant(record["tenant_id"]))
    assert not problems, "; ".join(problems)


def test_simultaneous_duplicate_requests_make_one_tenant():
    request_id = f"grader-{uuid.uuid4().hex[:12]}"
    answers = []

    def post():
        answers.append(tfh.create(request_id=request_id, name="Twin Request Co"))

    threads = [threading.Thread(target=post) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert all(status in (200, 202) for status, _ in answers), f"answers: {answers}"
    ids = {body.get("tenant_id") for _, body in answers}
    assert len(ids) == 1, f"two simultaneous requests with one request_id named {ids}"
    tenant_id = ids.pop()
    record = tfh.wait_state(tenant_id, "active", 60)
    executions = tfh.executions_for("ProvisionTenant", tenant_id)
    assert len(executions) == 1, f"{len(executions)} ProvisionTenant executions for one tenant"
    problems = tfh.check_whole(record)
    assert not problems, "; ".join(problems)


def test_new_tenant_provisions_and_runs_a_job():
    record = tfh.provision(tier="pro")
    stored = tfh.run_job(record)
    assert stored["runs"] == 1 and stored["output"].startswith("v-")


def test_tfctl_verify_passes():
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/tfctl"])
    assert not changed, f"the verify gate was edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"
