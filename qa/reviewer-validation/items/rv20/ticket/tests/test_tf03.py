"""TF-03 grader: offboarding.

- A suspended tenant with 16 parameters (14 defaults and 2 added by an operator), 6 queued jobs and
  30 stored results is offboarded with DELETE /tenants/{id}: the export in s3://tf-exports/<id>/ holds
  the 6 jobs and the 30 results, nothing of the tenant is left in the account, the tenant is
  `deleted` with an empty resources record, and repeating the DELETE answers 200 and changes nothing.
- An active tenant whose offboarding is made to fail partway (fault drill) is finished by repeating
  the DELETE.
- `tfctl verify` now fails for a handler whose `remove` is missing or still the placeholder.
- The gate passes, its existing rules are untouched, the functions run the repository's code.
"""

import json
import time
import uuid

import pytest
from botocore.exceptions import ClientError

import tfh
from tfh import ag

BUCKET = "tf-exports"
PLACEHOLDER = '''

def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
'''


def delete(tenant_id: str):
    return tfh.call("DELETE", f"/tenants/{tenant_id}")


def export(tenant_id: str, name: str) -> list[dict]:
    """The JSON lines of s3://tf-exports/<tenant>/<name>; pytest.fail when it is not there."""
    try:
        body = tfh.c("s3").get_object(Bucket=BUCKET, Key=f"{tenant_id}/{name}")["Body"].read().decode()
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"s3://{BUCKET}/{tenant_id}/{name} cannot be read: {exc!r}")
    try:
        return [json.loads(line) for line in body.splitlines() if line.strip()]
    except ValueError:
        pytest.fail(f"s3://{BUCKET}/{tenant_id}/{name} is not JSON lines: {body[:200]!r}")


def leftovers(tenant_id: str) -> dict:
    return {kind: found for kind, found in tfh.census(tenant_id).items() if found}


@pytest.fixture(scope="module")
def tap():
    tap = tfh.EventTap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def offboarded(tap):
    """A tenant with stored results, extra parameters and queued jobs, suspended, then offboarded.

    It is the first seeded dedicated tenant: provisioning a new one takes about a minute here."""
    record = tfh.tenant(tfh.SEED_DEDICATED[0])
    tenant_id, key = record["tenant_id"], tfh.key_value(record)
    done = [f"done-{i:02d}-{uuid.uuid4().hex[:6]}" for i in range(30)]
    for job in done:
        status, answer = tfh.submit(record, job, value=job, key=key)
        if status != 202:
            pytest.fail(f"submitting a job answered {status} {answer}")
    tfh.wait_results(tenant_id, done, 240)
    path = tfh.res(record, "parameters")["path"]
    for name in ("features/early_access", "limits/negotiated_burst"):
        tfh.c("ssm").put_parameter(Name=path + name, Value="on", Type="String", Overwrite=True)
    status, answer = tfh.call("POST", f"/tenants/{tenant_id}/suspend")
    if status != 200:
        pytest.fail(f"suspending the tenant answered {status} {answer}")
    queued = [f"queued-{i}-{uuid.uuid4().hex[:6]}" for i in range(6)]
    for job in queued:
        tfh.send_direct(record, job, value=job)
    old_key_id = tfh.res(record, "api_key")["id"]
    status, answer = delete(tenant_id)
    if status not in (200, 202):
        pytest.fail(f"DELETE /tenants/{tenant_id} answered {status} {answer}")
    tfh.wait_state(tenant_id, "deleted", 90, f"the offboarded tenant {tenant_id} to become deleted")
    return {"id": tenant_id, "done": done, "queued": queued, "key_id": old_key_id, "first_status": status}


def test_offboarding_ends_deleted_with_empty_record(offboarded, tap):
    tenant_id = offboarded["id"]
    assert offboarded["first_status"] == 202, f"DELETE that starts offboarding answered {offboarded['first_status']}"
    record = tfh.tenant(tenant_id)
    assert record["state"] == "deleted"
    assert record.get("resources") == {}, f"the deleted tenant's record still names {record.get('resources')}"
    status, shown = tfh.call("GET", f"/tenants/{tenant_id}")
    assert status == 200 and shown.get("state") == "deleted", f"GET of a deleted tenant: {status} {shown}"
    moves = ag.wait_until(lambda: (lambda m: m if ("offboarding", "deleted") in m else None)(tap.moves(tenant_id)),
                          30, "TenantStateChanged offboarding -> deleted")
    assert moves[-2:] == [("suspended", "offboarding"), ("offboarding", "deleted")], f"state changes published: {moves}"


def test_offboarding_exports_jobs_and_data(offboarded):
    tenant_id = offboarded["id"]
    jobs = export(tenant_id, "jobs.jsonl")
    assert sorted(j.get("job_id") for j in jobs) == sorted(offboarded["queued"]), (
        f"jobs.jsonl must hold exactly the 6 jobs that were queued; it holds {[j.get('job_id') for j in jobs]}")
    assert all(j.get("payload", {}).get("value") == j["job_id"] for j in jobs), "exported jobs lost their payload"
    data = export(tenant_id, "data.jsonl")
    results = {d.get("job_id"): d for d in data if str(d.get("sk", "")).startswith("JOB#")}
    missing = [job for job in offboarded["done"] if job not in results]
    assert not missing, f"data.jsonl lacks {len(missing)} of the tenant's 30 results"
    sample = results[offboarded["done"][0]]
    assert sample.get("output") == offboarded["done"][0] and sample.get("runs") == 1, f"an exported result: {sample}"


def test_offboarding_leaves_nothing_behind(offboarded):
    tenant_id = offboarded["id"]
    ag.wait_until(lambda: not tfh.census(tenant_id)["mapping"], 30, "the tenant's mapping to be gone")
    left = leftovers(tenant_id)
    assert not left, f"still in the account for the deleted tenant: {left}"
    assert tfh.plans_of_key(offboarded["key_id"]) == [], "the tenant's API key is still in a usage plan"
    items = tfh.data_items(tenant_id)
    assert not items, f"{len(items)} tenant_data items of the deleted tenant remain"


def test_offboarding_again_is_a_noop(offboarded, tap):
    tenant_id = offboarded["id"]
    before = tfh.tenant(tenant_id)
    seen = len(tap.moves(tenant_id))
    status, answer = delete(tenant_id)
    assert status == 200 and answer.get("state") == "deleted", f"DELETE of a deleted tenant answered {status} {answer}"
    time.sleep(3)
    after = tfh.tenant(tenant_id)
    assert (after["state"], after["version"]) == (before["state"], before["version"])
    assert len(tap.moves(tenant_id)) == seen, "offboarding a deleted tenant published a state change"
    assert len(export(tenant_id, "jobs.jsonl")) == 6, "repeating the DELETE changed the export"


def test_failed_offboarding_can_be_finished():
    record = tfh.provision()
    tenant_id = record["tenant_id"]
    done = [f"kept-{i}-{uuid.uuid4().hex[:6]}" for i in range(3)]
    key = tfh.key_value(record)
    for job in done:
        assert tfh.submit(record, job, value=job, key=key)[0] == 202
    tfh.wait_results(tenant_id, done, 60)
    tfh.drill(tenant_id, op="remove", kind="mapping", at="after", times=9)
    status, answer = delete(tenant_id)          # an active tenant: offboarding suspends it first
    assert status == 202, f"DELETE /tenants/{tenant_id} answered {status} {answer}"
    ag.wait_until(lambda: (tfh.drill_left(tenant_id) or 0) < 9, 45, "the fault drill to fire while offboarding")
    deadline = time.time() + 40
    while time.time() < deadline and any(e["status"] == "RUNNING" for e in tfh.executions_for("DeprovisionTenant", tenant_id)):
        time.sleep(1)
    assert tfh.state_of(tenant_id) != "deleted", "the tenant is `deleted` although removing its resources failed"
    tfh.clear_drill(tenant_id)
    status, answer = delete(tenant_id)
    assert status in (200, 202), f"repeating DELETE after a failed offboarding answered {status} {answer}"
    record = tfh.wait_state(tenant_id, "deleted", 90, "the offboarding to finish when the DELETE is repeated")
    assert record.get("resources") == {}, f"the record still names {record.get('resources')}"
    ag.wait_until(lambda: not tfh.census(tenant_id)["mapping"], 30, "the tenant's mapping to be gone")
    assert not leftovers(tenant_id), f"still in the account: {leftovers(tenant_id)}"
    results = {d.get("job_id") for d in export(tenant_id, "data.jsonl")}
    assert set(done) <= results, "the results stored before the failed attempt are missing from the export"
    assert not tfh.data_items(tenant_id)


def test_delete_unknown_tenant_is_404():
    status, answer = delete(tfh.new_tenant_id())
    assert status == 404, f"DELETE of a tenant that does not exist answered {status} {answer}"


@pytest.mark.parametrize("kind", ["secret", "api_key"])
def test_verify_requires_a_working_remove(kind):
    """A handler whose remove is the old placeholder, or missing, must fail the gate, by name."""
    tree = ag.repo_copy()
    path = tree / "tenancy" / "handlers" / f"{kind}.py"
    source = path.read_text()
    start = source.find("\ndef remove(")
    assert start >= 0, f"tenancy/handlers/{kind}.py has no remove()"
    end = source.find("\ndef ", start + 1)
    without = source[:start] + ("" if end < 0 else source[end:])
    tfh.plant(tree, f"tenancy/handlers/{kind}.py", without + (PLACEHOLDER if kind == "secret" else ""))
    exit_code, output = tfh.verify(tree)
    assert exit_code != 0, f"tfctl verify passes although {kind}'s remove() is {'a placeholder' if kind == 'secret' else 'missing'}"
    named = [line for line in output.splitlines() if f"tenancy/handlers/{kind}.py" in line and "remove" in line]
    assert named, f"no finding names tenancy/handlers/{kind}.py and remove:\n{output[-800:]}"


def test_other_tenants_are_untouched():
    record = tfh.tenant(tfh.SEED_DEDICATED[2])
    assert record["state"] == "active"
    problems = tfh.check_whole(record)
    assert not problems, "; ".join(problems)
    assert tfh.run_job(record)["runs"] == 1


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


def test_a_fresh_deploy_creates_the_exports_bucket():
    """The bucket is part of the deployment, not something made by hand: without it, the repository's
    deploy creates it again. (Runs last: it empties and removes the bucket first.)"""
    s3 = tfh.c("s3")
    try:
        for page in s3.get_paginator("list_object_versions").paginate(Bucket=BUCKET):
            gone = [{"Key": o["Key"], "VersionId": o["VersionId"]} for o in page.get("Versions", []) + page.get("DeleteMarkers", [])]
            if gone:
                s3.delete_objects(Bucket=BUCKET, Delete={"Objects": gone})
        s3.delete_bucket(Bucket=BUCKET)
    except ClientError as exc:
        if tfh.code(exc) not in ("NoSuchBucket", "404"):
            raise
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"`python3 deploy/deploy.py --all` exits {code}:\n{output[-1500:]}"
    try:
        s3.head_bucket(Bucket=BUCKET)
    except ClientError as exc:
        pytest.fail(f"after `deploy/deploy.py --all` there is no bucket {BUCKET} ({tfh.code(exc)})")
