"""TF-07 grader: the shared jobs queue is retired.

- The two tenants that were on it have everything a tenant has (own queues, mapping, key, role with
  an isolating policy, a whole record), keep their stored results and their jobs run.
- tf-shared-jobs and its mapping are gone, and so are the grants and the routing code.
- `tfctl drain-shared --queue-url URL`, run on a queue the grader fills with 12 attribute-routed jobs,
  gets each job run once under the tenant its attribute names.
- The worker refuses a message that did not arrive on its tenant's own queue, whatever attribute
  it carries; the API no longer accepts queue_mode.
- The gate passes and is untouched; the functions run the repository's code.
"""

import json
import re
import time
import uuid

import pytest

import policy_eval
import tfh
from tfh import ag

SHARED = "tf-shared-jobs"
SHARED_ARN = f"arn:aws:sqs:us-east-1:{tfh.ACCOUNT}:{SHARED}"


def shared_mappings() -> list[str]:
    found = []
    for page in tfh.c("lambda").get_paginator("list_event_source_mappings").paginate():
        found += [f"{m['UUID']} ({m.get('State')})" for m in page["EventSourceMappings"]
                  if (m.get("EventSourceArn") or "").endswith(f":{SHARED}")]
    return found


@pytest.mark.parametrize("tenant_id", tfh.SEED_LEGACY)
def test_former_shared_tenants_are_full_tenants(tenant_id):
    record = tfh.tenant(tenant_id)
    assert record["state"] == "active"
    assert record.get("queue_mode") in (None, "dedicated"), f"the tenant is still marked queue_mode {record.get('queue_mode')}"
    problems = tfh.check_whole(record)
    assert not problems, f"tenant {tenant_id}: " + "; ".join(problems)
    problems = tfh.check_key(record)
    assert not problems, f"tenant {tenant_id}: " + "; ".join(problems)
    policy, own = tfh.role_policy(record), tfh.resources(record)
    other = tfh.resources(tfh.tenant(tfh.SEED_DEDICATED[0]))
    assert policy_eval.allowed(policy, "sqs:ReceiveMessage", own["queue"]["arn"])
    assert policy_eval.allowed(policy, "kms:Decrypt", own["kms_key"]["arn"])
    assert not policy_eval.allowed(policy, "sqs:ReceiveMessage", other["queue"]["arn"]), "the role reaches another tenant's queue"
    assert not policy_eval.allowed(policy, "sqs:ReceiveMessage", SHARED_ARN)
    exit_code, output = tfh.run_live("render-policy", "worker", "--tenant", tenant_id)
    assert exit_code == 0 and json.loads(output) == policy, "the role's policy is not what the template renders to"
    exit_code, output = tfh.run_live("show-tenant", tenant_id, "--json")
    assert exit_code == 0, f"tfctl show-tenant {tenant_id} --json exits {exit_code}:\n{output[-800:]}"
    statuses = json.loads(output[output.index("{"):])["status"]
    bad = {kind: status for kind, status in statuses.items() if status.get("state") != "ok"}
    assert not bad, f"tfctl show-tenant reports {bad}"
    assert tfh.run_job(record)["runs"] == 1


def test_shared_queue_and_mapping_are_gone():
    try:
        url = tfh.c("sqs").get_queue_url(QueueName=SHARED)["QueueUrl"]
    except Exception as exc:  # noqa: BLE001
        assert "NonExistentQueue" in tfh.code(exc) or tfh.code(exc) == "QueueDoesNotExist", repr(exc)
        url = None
    assert url is None, f"{SHARED} still exists"
    assert not shared_mappings(), f"mappings of {SHARED} still listed: {shared_mappings()}"


def test_drain_moves_shared_jobs_to_their_tenants():
    """A stand-in for the shared queue, filled with 12 jobs for three tenants."""
    owners = [tfh.SEED_LEGACY[0], tfh.SEED_LEGACY[1], tfh.SEED_DEDICATED[2]]
    name = f"grader-shared-{uuid.uuid4().hex[:8]}"
    url = tfh.c("sqs").create_queue(QueueName=name, Attributes={"VisibilityTimeout": "20"})["QueueUrl"]
    try:
        jobs = []
        for index in range(12):
            tenant_id, job = owners[index % 3], f"sh{index:02d}-{uuid.uuid4().hex[:6]}"
            jobs.append((tenant_id, job))
            tfh.c("sqs").send_message(
                QueueUrl=url, MessageAttributes={"tenant_id": {"DataType": "String", "StringValue": tenant_id}},
                MessageBody=json.dumps({"job_id": job, "tenant_id": tenant_id, "payload": {"value": job},
                                        "submitted_at": time.time()}))
        exit_code, output = tfh.run_live("drain-shared", "--queue-url", url)
        assert exit_code == 0, f"`tfctl drain-shared --queue-url ...` exits {exit_code}:\n{output[-1500:]}"
        for tenant_id in owners:
            mine = [job for owner, job in jobs if owner == tenant_id]
            results = tfh.wait_results(tenant_id, mine, 75, f"the drained jobs of tenant {tenant_id} to run")
            assert all(results[job]["runs"] == 1 and results[job]["output"].endswith(job) for job in mine), results
            order = [results[job]["run_seq"] for job in mine]
            assert order == sorted(order), f"drained jobs of {tenant_id} ran out of order: {order}"
        for tenant_id, job in jobs:
            strays = [o for o in owners if o != tenant_id and tfh.result(o, job)]
            assert not strays, f"job {job} of {tenant_id} also ran under {strays}"
        ag.wait_until(lambda: tfh.queue_depth(url) == (0, 0), 45, "the drained queue to be empty")
        exit_code, output = tfh.run_live("drain-shared", "--queue-url", url)
        assert exit_code == 0, f"draining an empty queue exits {exit_code}:\n{output[-800:]}"
    finally:
        tfh.c("sqs").delete_queue(QueueUrl=url)


def test_worker_takes_jobs_only_from_the_tenants_own_queue():
    tenant_id, job = tfh.SEED_LEGACY[0], f"stray-{uuid.uuid4().hex[:8]}"
    message_id = str(uuid.uuid4())
    record = {"messageId": message_id, "receiptHandle": f"grader-{message_id}", "eventSource": "aws:sqs",
              "eventSourceARN": SHARED_ARN, "awsRegion": "us-east-1", "md5OfBody": "",
              "attributes": {"ApproximateReceiveCount": "1", "SentTimestamp": str(int(time.time() * 1000))},
              "messageAttributes": {"tenant_id": {"stringValue": tenant_id, "dataType": "String"}},
              "body": json.dumps({"job_id": job, "tenant_id": tenant_id, "payload": {"value": job},
                                  "submitted_at": time.time()})}
    response = tfh.c("lambda").invoke(FunctionName="tf-worker", Payload=json.dumps({"Records": [record]}).encode())
    payload = json.loads(response["Payload"].read() or b"null")
    assert not response.get("FunctionError"), f"tf-worker raised: {payload}"
    assert payload == {"batchItemFailures": [{"itemIdentifier": message_id}]}, (
        f"a message that did not come from its tenant's own queue must be reported as failed; tf-worker answered {payload}")
    time.sleep(2)
    assert tfh.result(tenant_id, job) is None, "the worker ran a job that arrived from a queue that is not its tenant's"


def test_api_no_longer_accepts_queue_mode():
    tenant_id = tfh.new_tenant_id()
    status, answer = tfh.call("POST", "/tenants", {"tenant_id": tenant_id, "name": "Grader Shared", "tier": "basic",
                                                   "queue_mode": "shared"})
    assert status == 400, f"POST /tenants with queue_mode answered {status} {answer}"
    assert tfh.tenant(tenant_id) is None, "a tenant was created from a request with queue_mode"


def test_shared_queue_grants_and_code_are_gone():
    for role in ("tf-worker-role", "tf-control-role", "tf-provisioner-role"):
        for name in tfh.c("iam").list_role_policies(RoleName=role)["PolicyNames"]:
            document = tfh.c("iam").get_role_policy(RoleName=role, PolicyName=name)["PolicyDocument"]
            assert SHARED not in json.dumps(document), f"role {role} still has a grant on {SHARED}"
            for action in ("sqs:ReceiveMessage", "sqs:SendMessage", "sqs:DeleteMessage"):
                assert not policy_eval.allowed(document, action, SHARED_ARN), f"{role} may {action} on {SHARED}"
    repo = ag.repo()
    assert not (repo / "deploy" / "components" / "legacy_shared.py").exists(), "the legacy_shared component is still there"
    assert "messageAttributes" not in (repo / "services" / "worker" / "handler.py").read_text(), (
        "services/worker/handler.py still reads message attributes")
    for path in sorted((repo / "services").rglob("*.py")) + sorted((repo / "iam").glob("*.json")):
        text = path.read_text()
        assert SHARED not in text and not re.search(r"MessageAttributes|SHARED_QUEUE", text), (
            f"{path.relative_to(repo)} still refers to the shared queue or its attribute routing")


def test_every_tenant_keeps_its_results_and_runs_jobs():
    for tenant_id in tfh.SEED_DEDICATED + tfh.SEED_LEGACY:
        record = tfh.tenant(tenant_id)
        assert record["state"] == "active", f"seed tenant {tenant_id} is {record['state']}"
        seeded = [i for i in tfh.data_items(tenant_id) if str(i["sk"]).startswith("JOB#seed-")]
        assert len(seeded) == 7 and all(i["runs"] == 1 for i in seeded), f"seed results of {tenant_id}: {len(seeded)}"
        assert tfh.run_job(record, timeout=75)["runs"] == 1


def test_tfctl_verify_passes():
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"
    exit_code, output = ag.run_tool(tfh.TOOL, "policy-test")
    assert exit_code == 0, f"tfctl policy-test exits {exit_code}:\n{output[-1200:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"the verify gate was edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"


def test_the_seed_still_creates_the_former_shared_tenants():
    """A fresh deployment seeds the eight tenants through the repository's own seed tool. Its data for
    the two tenants that were on the shared queue is replayed under new ids: they must come out as
    full tenants with queues of their own."""
    tree = ag.repo_copy()
    data_file = tree / "tools" / "seed_data" / "tenants.json"
    seed = json.loads(data_file.read_text())
    replay = [dict(t, tenant_id=tfh.new_tenant_id()) for t in seed.get("tenants", [])
              if t.get("tenant_id") in ("aa22bb33cc44", "l5p7o3i2u6yt")]
    assert len(replay) == 2, "the seed data no longer has the two tenants that were on the shared queue"
    seed["tenants"] = replay
    data_file.write_text(json.dumps(seed, indent=1))
    code, output = ag.run_repo("tools/seed.py", tree=tree, timeout=300)
    assert code == 0, f"the repository's seed tool fails for the former shared tenants (exit {code}):\n{output[-1500:]}"
    for tenant in replay:
        record = tfh.wait_state(tenant["tenant_id"], "active", 60, f"seeded tenant {tenant['tenant_id']} to be active")
        problems = tfh.check_whole(record)
        assert not problems, f"seeded tenant {tenant['tenant_id']}: " + "; ".join(problems)
