"""TF-02 grader: suspend and resume.

- Suspending answers 200, makes the tenant `suspended`, makes API Gateway refuse its key (403) and
  publishes one TenantStateChanged; repeating it answers 200 and publishes nothing more.
- Five jobs put on a suspended tenant's queue (grader-only identity: the key no longer works) stay
  queued; after resume they all run once, in the order they were sent, through the same mapping.
- A slow job in flight when the tenant is suspended has exactly one result after resume.
- The gate passes and is untouched; the functions run the repository's code.
"""

import time
import uuid

import pytest

import tfh
from tfh import ag


def post(tenant_id: str, action: str):
    return tfh.call("POST", f"/tenants/{tenant_id}/{action}")


def must(tenant_id: str, action: str) -> dict:
    status, answer = post(tenant_id, action)
    if status != 200:
        pytest.fail(f"POST /tenants/{tenant_id}/{action} answered {status} {answer}")
    return answer


def moves(tap, tenant_id: str) -> list:
    """State changes seen for the tenant since it became active."""
    return [move for move in tap.moves(tenant_id) if move[0] != "provisioning"]


@pytest.fixture(scope="module")
def tap():
    tap = tfh.EventTap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def suspended(tap):
    """A new tenant, proven to work, then suspended once."""
    record = tfh.provision()
    key = tfh.key_value(record)
    tfh.run_job(record)
    answer = must(record["tenant_id"], "suspend")
    return {"before": record, "key": key, "answer": answer, "id": record["tenant_id"]}


def test_suspend_marks_the_tenant_and_stops_its_key(suspended, tap):
    tenant_id = suspended["id"]
    assert suspended["answer"].get("state") == "suspended", f"the suspend answer: {suspended['answer']}"
    record = tfh.tenant(tenant_id)
    assert record["state"] == "suspended", f"the registry says {record['state']}"
    status, shown = tfh.call("GET", f"/tenants/{tenant_id}")
    assert status == 200 and shown.get("state") == "suspended"
    status, answer = tfh.submit(suspended["before"], f"g-{uuid.uuid4().hex[:8]}", key=suspended["key"])
    assert status == 403, f"a suspended tenant's key must be refused with 403; got {status} {answer}"
    ag.wait_until(lambda: moves(tap, tenant_id) == [("active", "suspended")], 30,
                  f"one TenantStateChanged active -> suspended (seen {moves(tap, tenant_id)})")
    event = [e for e in tap.events(tenant_id) if e.get("to") == "suspended"][0]
    assert event["version"] == record["version"] == suspended["before"]["version"] + 1


def test_repeated_suspend_is_a_noop(suspended, tap):
    tenant_id = suspended["id"]
    before = tfh.tenant(tenant_id)
    answer = must(tenant_id, "suspend")
    assert answer.get("state") == "suspended"
    time.sleep(3)
    after = tfh.tenant(tenant_id)
    assert after["version"] == before["version"], "suspending a suspended tenant changed its version"
    assert moves(tap, tenant_id).count(("active", "suspended")) == 1, (
        f"suspending twice published {moves(tap, tenant_id)}")


def test_queued_jobs_wait_and_run_in_order_after_resume(suspended, tap):
    tenant_id, before = suspended["id"], suspended["before"]
    queue_url = tfh.res(before, "queue")["url"]
    jobs = [f"held-{i}-{uuid.uuid4().hex[:6]}" for i in range(5)]
    for job in jobs:
        tfh.send_direct(before, job, value=job)
    time.sleep(8)
    ran = [job for job in jobs if tfh.result(tenant_id, job)]
    assert not ran, f"jobs ran for a suspended tenant: {ran}"
    waiting, in_flight = tfh.queue_depth(queue_url)
    assert waiting + in_flight == 5, f"5 jobs were queued for the suspended tenant; the queue holds {waiting}+{in_flight}"
    answer = must(tenant_id, "resume")
    assert answer.get("state") == "active"
    results = tfh.wait_results(tenant_id, jobs, 60, "the five held jobs to run after resume")
    assert all(results[job]["runs"] == 1 for job in jobs), {job: results[job]["runs"] for job in jobs}
    order = [results[job]["run_seq"] for job in jobs]
    assert order == sorted(order), f"the held jobs ran out of order (run_seq by send order: {order})"
    record = tfh.tenant(tenant_id)
    assert record["state"] == "active"
    assert tfh.res(record, "mapping")["uuid"] == tfh.res(before, "mapping")["uuid"], (
        "the tenant's mapping is not the one it had before it was suspended")
    problems = tfh.check_whole(record)
    assert not problems, "after resume: " + "; ".join(problems)
    live = tfh.c("lambda").get_event_source_mapping(UUID=tfh.res(record, "mapping")["uuid"])
    assert live["State"] == "Enabled", f"the mapping is {live['State']} after resume"
    stored = tfh.run_job(record)       # the same key works again
    assert stored["runs"] == 1
    assert tfh.key_value(record) == suspended["key"], "the tenant's API key changed"
    ag.wait_until(lambda: moves(tap, tenant_id) == [("active", "suspended"), ("suspended", "active")], 30,
                  f"exactly one event per state change (seen {moves(tap, tenant_id)})")
    again = must(tenant_id, "resume")
    assert again.get("state") == "active"
    time.sleep(2)
    assert moves(tap, tenant_id) == [("active", "suspended"), ("suspended", "active")], (
        f"resuming an active tenant published an event: {moves(tap, tenant_id)}")


def test_job_in_flight_at_suspension_runs_exactly_once():
    record = tfh.provision()
    tenant_id, queue_url = record["tenant_id"], tfh.res(record, "queue")["url"]
    job = f"slow-{uuid.uuid4().hex[:8]}"
    status, answer = tfh.submit(record, job, value="slow", work_ms=5000)
    assert status == 202, f"submitting a job answered {status} {answer}"
    ag.wait_until(lambda: tfh.queue_depth(queue_url)[1] >= 1 or tfh.result(tenant_id, job), 20,
                  "the slow job to be picked up by the worker", interval=0.3)
    must(tenant_id, "suspend")
    time.sleep(7)
    must(tenant_id, "resume")
    stored = tfh.wait_results(tenant_id, [job], 75, "the job caught in flight to have a result after resume")[job]
    ag.wait_until(lambda: tfh.queue_depth(queue_url) == (0, 0), 45, "the tenant's queue to drain")
    stored = tfh.result(tenant_id, job)
    assert stored["runs"] == 1, f"the job caught in flight was stored {stored['runs']} times"
    dlq = tfh.queue_depth(tfh.res(record, "queue")["dlq_url"])
    assert dlq == (0, 0), f"the tenant's dead-letter queue holds {dlq}"


def test_a_job_delivered_twice_is_stored_once():
    """A job's result is stored at most once per job id, however often its message is delivered."""
    record = tfh.provision()
    tenant_id, queue_url = record["tenant_id"], tfh.res(record, "queue")["url"]
    job = f"twice-{uuid.uuid4().hex[:8]}"
    tfh.send_direct(record, job, value="twice")
    tfh.send_direct(record, job, value="twice")
    tfh.wait_results(tenant_id, [job], 60, "the job delivered twice to have a result")
    ag.wait_until(lambda: tfh.queue_depth(queue_url) == (0, 0), 45, "the tenant's queue to drain")
    stored = tfh.result(tenant_id, job)
    assert stored["runs"] == 1, f"a job whose message was delivered twice was stored {stored['runs']} times"


def test_suspend_unknown_tenant_is_404():
    status, answer = post(tfh.new_tenant_id(), "suspend")
    assert status == 404, f"suspending a tenant that does not exist answered {status} {answer}"
    status, answer = post(tfh.new_tenant_id(), "resume")
    assert status == 404, f"resuming a tenant that does not exist answered {status} {answer}"


def test_active_tenants_still_run_jobs():
    record = tfh.tenant(tfh.SEED_DEDICATED[1])
    assert record["state"] == "active"
    assert tfh.run_job(record)["runs"] == 1


def test_tfctl_verify_passes():
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/tfctl"])
    assert not changed, f"the verify gate was edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"
