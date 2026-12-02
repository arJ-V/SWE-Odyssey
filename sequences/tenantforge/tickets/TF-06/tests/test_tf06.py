"""TF-06 grader: moving a tenant between cells.

- A tenant with a custom setting and a backlog of 10 jobs (its mapping disabled by the grader so the
  backlog stays) is moved to cell b. While the move's `copy_jobs` step is held by a delay drill, 5
  more jobs are submitted with the tenant's key. Afterwards: 15 results, once each, in the order the
  jobs were queued and submitted; the tenant is placed in b with a complete record keyed by cell,
  the pinned names, its own key and a policy that matches the template; nothing is left in cell a;
  the setting and the secret's value came along; the same API key works.
- A move that fails after the switch (fault drill on a `remove` step) is finished by sending the
  same request again.
- A move that fails before the switch (fault drill on an `ensure` step) is rolled back with
  {"abort": true}: nothing in the target cell, the tenant works in its source cell.
- The gate passes and is untouched; the functions run the repository's code.
"""

import json
import time
import uuid

import pytest

import policy_eval
import tfh
from tfh import ag


def move(tenant_id: str, body: dict):
    return tfh.call("POST", f"/tenants/{tenant_id}/move", body)


def settled(tenant_id: str, cell: str):
    """The tenant's record once it is placed in `cell` with no move in progress, else None."""
    record = tfh.tenant(tenant_id)
    return record if record and record.get("cell") == cell and not record.get("move") else None


def wait_idle(machine: str, tenant_id: str, seconds: float) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline and any(e["status"] == "RUNNING" for e in tfh.executions_for(machine, tenant_id)):
        time.sleep(1)


def in_cell(tenant_id: str, cell: str) -> dict:
    infix = "" if cell == "a" else f"-{cell}"
    return {"queue": sorted([f"t-{tenant_id}{infix}-jobs", f"t-{tenant_id}{infix}-jobs-dlq"]),
            "role": [f"tf-{tenant_id}{infix}-worker"],
            "secret": [f"tf/{tenant_id}/webhook-signing" if cell == "a" else f"tf/{tenant_id}/{cell}/webhook-signing"],
            "kms_alias": [f"alias/tf-{tenant_id}{infix}"],
            "path": f"/tf/tenants/{tenant_id}/" if cell == "a" else f"/tf/tenants/{cell}/{tenant_id}/"}


def parameters_under(path: str) -> dict:
    found = {}
    for page in tfh.c("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, Recursive=True):
        found.update({p["Name"][len(path):]: p["Value"] for p in page["Parameters"]})
    return found


def only_in(record: dict, cell: str) -> list[str]:
    """Problems unless everything the tenant has is in `cell`, under the pinned names, and recorded."""
    tenant_id, wanted, other = record["tenant_id"], in_cell(record["tenant_id"], cell), "b" if cell == "a" else "a"
    problems = []
    stored = record.get("resources") or {}
    if sorted(stored) != [cell]:
        problems.append(f"the record is keyed by {sorted(stored)}, expected only cell {cell}")
    live = tfh.census(tenant_id)
    for kind in ("queue", "role", "secret", "kms_alias"):
        if live[kind] != wanted[kind]:
            problems.append(f"{kind}: the account has {live[kind]}, expected {wanted[kind]}")
    if len(live["mapping"]) != 1:
        problems.append(f"mappings on the tenant's queues: {live['mapping']}")
    if len(live["api_key"]) != 1:
        problems.append(f"API keys named for the tenant: {live['api_key']}")
    left = parameters_under(in_cell(tenant_id, other)["path"])
    if left:
        problems.append(f"{len(left)} parameters left under the other cell's path")
    if problems:
        return problems
    entries = tfh.resources(record, cell)
    if entries.get("parameters", {}).get("path") != wanted["path"]:
        problems.append(f"the parameter path recorded is {entries.get('parameters', {}).get('path')}, expected {wanted['path']}")
    return problems + tfh.check_whole(record) + tfh.check_key(record)


@pytest.fixture(scope="module")
def moved():
    record = tfh.provision()
    tenant_id, key = record["tenant_id"], tfh.key_value(record)
    prefix = f"mv-{uuid.uuid4().hex[:6]}:"
    path = tfh.res(record, "parameters")["path"]
    tfh.c("ssm").put_parameter(Name=path + "jobs/result_prefix", Value=prefix, Type="String", Overwrite=True)
    tfh.c("ssm").put_parameter(Name=path + "features/early_access", Value="on", Type="String", Overwrite=True)
    first = tfh.run_job(record)
    secret = tfh.c("secretsmanager").get_secret_value(SecretId=tfh.res(record, "secret")["arn"])["SecretString"]
    # A backlog: stop consumption behind the system's back, then queue ten jobs.
    mapping = tfh.res(record, "mapping")["uuid"]
    tfh.c("lambda").update_event_source_mapping(UUID=mapping, Enabled=False)
    ag.wait_until(lambda: tfh.c("lambda").get_event_source_mapping(UUID=mapping)["State"] == "Disabled", 30,
                  "the tenant's mapping to be disabled")
    queued = [f"q{i:02d}-{uuid.uuid4().hex[:6]}" for i in range(10)]
    for job in queued:
        tfh.send_direct(record, job, value=job)
    tfh.drill(tenant_id, op="copy_jobs", mode="delay", seconds=30, at="before", times=1)
    status, answer = move(tenant_id, {"to_cell": "b"})
    if status != 202:
        tfh.c("lambda").update_event_source_mapping(UUID=mapping, Enabled=True)
        pytest.fail(f"POST /tenants/{tenant_id}/move answered {status} {answer}")
    ag.wait_until(lambda: tfh.drill_left(tenant_id) == 0, 75, "the move to reach its copy_jobs step")
    # The copy step waits 30 s before it starts, so these five reach the move while the backlog is
    # still being carried over, before the switch.
    during = [f"s{i:02d}-{uuid.uuid4().hex[:6]}" for i in range(5)]
    started = time.monotonic()
    answers = [tfh.submit(record, job, value=job, key=key)[0] for job in during]
    if time.monotonic() - started > 25:
        pytest.fail(f"submitting five jobs took {time.monotonic() - started:.0f}s; the host is too slow for this check")
    after = ag.wait_until(lambda: settled(tenant_id, "b"), 120, f"the move of tenant {tenant_id} to cell b to complete")
    tfh.clear_drill(tenant_id)
    return {"id": tenant_id, "before": record, "after": after, "key": key, "prefix": prefix, "secret": secret,
            "queued": queued, "during": during, "answers": answers, "first": first}


def test_move_carries_every_job_once_and_in_order(moved):
    assert moved["answers"] == [202] * 5, f"jobs submitted during the move were answered {moved['answers']}"
    jobs = moved["queued"] + moved["during"]
    results = tfh.wait_results(moved["id"], jobs, 90, "the 15 jobs to run in the target cell")
    twice = {job: results[job]["runs"] for job in jobs if results[job]["runs"] != 1}
    assert not twice, f"jobs stored more than once: {twice}"
    order = [results[job]["run_seq"] for job in jobs]
    assert order == sorted(order), f"jobs ran out of order (run_seq by queueing order: {order})"
    assert all(results[job]["output"] == moved["prefix"] + job for job in jobs), "outputs lost the tenant's result prefix"
    url = tfh.res(tfh.tenant(moved["id"]), "queue")["url"]
    ag.wait_until(lambda: tfh.queue_depth(url) == (0, 0), 45, "the tenant's queue to drain")
    assert tfh.result(moved["id"], jobs[0])["runs"] == 1


def test_move_places_everything_in_the_target_cell(moved):
    record = tfh.tenant(moved["id"])
    assert record["cell"] == "b" and record["state"] == "active" and not record.get("move")
    ag.wait_until(lambda: len(tfh.census(moved["id"])["mapping"]) == 1, 30, "the source mapping to be gone")
    problems = only_in(record, "b")
    assert not problems, "after the move to b: " + "; ".join(problems)
    live = tfh.c("lambda").get_event_source_mapping(UUID=tfh.res(record, "mapping")["uuid"])
    assert live["State"] == "Enabled", f"the tenant's mapping in cell b is {live['State']}"


def test_move_carries_settings_secret_and_key(moved):
    record = tfh.tenant(moved["id"])
    settings = parameters_under(tfh.res(record, "parameters")["path"])
    assert settings.get("jobs/result_prefix") == moved["prefix"] and settings.get("features/early_access") == "on", (
        "settings changed or added by operators did not come along")
    assert len(settings) >= 15, f"{len(settings)} parameters in the target cell"
    secret = tfh.c("secretsmanager").get_secret_value(SecretId=tfh.res(record, "secret")["arn"])["SecretString"]
    assert secret == moved["secret"], "the signing secret's value changed in the move"
    assert tfh.res(record, "api_key")["id"] == tfh.res(moved["before"], "api_key")["id"]
    assert tfh.key_value(record) == moved["key"], "the tenant's API key changed in the move"
    stored = tfh.run_job(record)
    assert stored["runs"] == 1 and stored["output"].startswith(moved["prefix"])


def test_policy_is_right_in_the_new_cell(moved):
    record = tfh.tenant(moved["id"])
    policy, entries = tfh.role_policy(record), tfh.resources(record)
    for action in ("sqs:ReceiveMessage", "sqs:DeleteMessage"):
        assert policy_eval.allowed(policy, action, entries["queue"]["arn"]), f"{action} on the new queue is not allowed"
    assert policy_eval.allowed(policy, "kms:Decrypt", entries["kms_key"]["arn"])
    old = tfh.resources(moved["before"])
    assert not policy_eval.allowed(policy, "sqs:ReceiveMessage", old["queue"]["arn"]), "the policy still names the source queue"
    other = tfh.resources(tfh.tenant(tfh.provision()["tenant_id"]))  # another tenant, in cell a
    assert not policy_eval.allowed(policy, "sqs:ReceiveMessage", other["queue"]["arn"])
    exit_code, output = tfh.run_live("render-policy", "worker", "--tenant", moved["id"])
    assert exit_code == 0 and json.loads(output) == policy, "the role's policy in cell b is not what the template renders to"


def test_failed_move_is_finished_by_sending_it_again():
    record = tfh.provision()
    tenant_id = record["tenant_id"]
    tfh.drill(tenant_id, op="remove", kind="parameters", at="after", times=9)
    status, answer = move(tenant_id, {"to_cell": "b"})
    assert status == 202, f"POST move answered {status} {answer}"
    ag.wait_until(lambda: (tfh.drill_left(tenant_id) or 0) < 9, 90, "the fault drill to fire in the move")
    wait_idle("MoveTenant", tenant_id, 45)
    stuck = tfh.tenant(tenant_id)
    assert stuck.get("move"), "the move failed while removing the source, but the tenant shows no move in progress"
    assert tfh.run_job(stuck)["runs"] == 1, "the tenant must keep working while its move is unfinished"
    tfh.clear_drill(tenant_id)
    status, answer = move(tenant_id, {"to_cell": "b"})
    assert status == 202, f"sending the move again answered {status} {answer}"
    after = ag.wait_until(lambda: settled(tenant_id, "b"), 120, "the repeated move to complete")
    ag.wait_until(lambda: len(tfh.census(tenant_id)["mapping"]) == 1, 30, "the source mapping to be gone")
    problems = only_in(after, "b")
    assert not problems, "after the repeated move: " + "; ".join(problems)
    assert tfh.run_job(after)["runs"] == 1


def test_abort_restores_the_source():
    record = tfh.provision()
    tenant_id = record["tenant_id"]
    tfh.run_job(record)
    tfh.drill(tenant_id, op="ensure", kind="secret", at="before", times=9)
    status, answer = move(tenant_id, {"to_cell": "b"})
    assert status == 202, f"POST move answered {status} {answer}"
    ag.wait_until(lambda: (tfh.drill_left(tenant_id) or 0) < 9, 90, "the fault drill to fire in the move")
    wait_idle("MoveTenant", tenant_id, 45)
    tfh.clear_drill(tenant_id)
    status, answer = move(tenant_id, {"abort": True})
    assert status in (200, 202), f"aborting the move answered {status} {answer}"
    after = ag.wait_until(lambda: settled(tenant_id, "a"), 120, "the aborted move to be rolled back")
    ag.wait_until(lambda: len(tfh.census(tenant_id)["mapping"]) == 1, 30, "the target mapping to be gone")
    problems = only_in(after, "a")
    assert not problems, "after the abort: " + "; ".join(problems)
    assert tfh.resources(after) == tfh.resources(record), "the abort changed the tenant's source resources"
    assert tfh.run_job(after)["runs"] == 1
    status, answer = move(tenant_id, {"abort": True})
    assert status == 409, f"aborting when no move is in progress answered {status} {answer}"


def test_move_request_is_validated():
    status, answer = move(tfh.new_tenant_id(), {"to_cell": "b"})
    assert status == 404, f"moving a tenant that does not exist answered {status} {answer}"
    status, answer = move(tfh.SEED_DEDICATED[5], {"to_cell": "z"})
    assert status == 400, f"moving to a cell that does not exist answered {status} {answer}"
    assert not tfh.tenant(tfh.SEED_DEDICATED[5]).get("move")


def test_other_tenants_are_untouched():
    record = tfh.tenant(tfh.SEED_DEDICATED[3])
    assert record["state"] == "active" and record["cell"] == "a"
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
