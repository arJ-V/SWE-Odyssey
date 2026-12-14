"""Grader helpers shared by the tenantforge tickets.

The master copy is sequences/tenantforge/testing/tfh.py; testing/sync_helpers.sh copies it into every
ticket's tests/ directory, because a ticket's tests (and the regression checks taken from them) run
with only their own directory beside them.

Everything here talks to the live platform with the grader-only identity unless it says otherwise,
and never imports the repository's code: the repository's tool is run in a subprocess as `nobody`.
"""

from __future__ import annotations

import base64
import configparser
import json
import os
import shutil
import sys
import time
import uuid

import pytest
import requests
from boto3.dynamodb.types import TypeDeserializer

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). ag.repo_copy() makes
# its copies in /tmp/atlas-copy-*, which the next step's setup does not scrub, and ag.run_tool() never
# removes the copy it makes: in a chain the next step's agent would find this step's graded tree there,
# with every probe and fixture a check wrote into a copy. Each copy moves under /tmp/odyssey-grade-*,
# which setup removes before the agent's turn. ag.run_tool() and ag.run_repo() look repo_copy up in ag
# when they run, so their copies move too. Drop this once the platform's repo_copy uses that prefix.
def _grade_repo_copy(source=None):
    copy = _platform_repo_copy(source)
    moved = copy.parent.with_name("odyssey-grade-" + copy.parent.name)
    copy.parent.rename(moved)
    return moved / copy.name


if not getattr(ag.repo_copy, "odyssey_grade", False):
    _platform_repo_copy = ag.repo_copy
    _grade_repo_copy.odyssey_grade = True
    ag.repo_copy = _grade_repo_copy

TOOL = "tfctl"
ACCOUNT = "000000000000"
SHARED_DIRS = ("common", "tenancy", "contracts", "iam")
FUNCTIONS = {"tf-control": "services/control", "tf-provisioner": "services/provisioner",
             "tf-worker": "services/worker"}
WORKER = "tf-worker"
SEED_DEDICATED = ("h3k7m2qp5xwa", "b6tq2z4ynf3c", "w2e5r7tyu3io", "q4a6s2d7f3gh", "z7x5c3v2b6nm", "k2j4h6g7f5d3")
SEED_LEGACY = ("aa22bb33cc44", "l5p7o3i2u6yt")
# What each kind's record entry must name (docs/adr/0005-recorded-resources.md).
RECORD_FIELDS = {"queue": ("url", "arn", "dlq_url", "dlq_arn"), "mapping": ("uuid",), "parameters": ("path",),
                 "secret": ("name", "arn"), "role": ("name", "arn"), "api_key": ("id", "usage_plan_id")}

_de = TypeDeserializer()
_clients: dict = {}
_api: dict = {}


def c(service: str, verifier: bool = True):
    if (service, verifier) not in _clients:
        _clients[(service, verifier)] = ag.client(service, verifier=verifier)
    return _clients[(service, verifier)]


def code(exc) -> str:
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")


def plain(value):
    """DynamoDB values as plain Python (Decimal -> int/float)."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, set)):
        return [plain(v) for v in value]
    if type(value).__name__ == "Decimal":
        return int(value) if value == int(value) else float(value)
    return value


# --- the API ---------------------------------------------------------------------------------------

def api(path: str) -> str:
    if "base" not in _api:
        _api["base"] = ag.api_url("ControlAPI", "prod", "/").rstrip("/")
    return _api["base"] + path


def call(method: str, path: str, body: dict | None = None, key: str | None = None, timeout: float = 45):
    """(status, decoded body) of a ControlAPI request; a transport error is (0, {"error": ...})."""
    try:
        response = requests.request(method, api(path), json=body, headers={"x-api-key": key} if key else {},
                                    timeout=timeout)
    except requests.RequestException as exc:
        return 0, {"error": repr(exc)}
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"text": response.text[:300]}


def new_tenant_id() -> str:
    return base64.b32encode(os.urandom(8)).decode().lower()[:12]


# --- tenants ---------------------------------------------------------------------------------------

def tenant(tenant_id: str) -> dict | None:
    raw = c("dynamodb").get_item(TableName="tenants", Key={"tenant_id": {"S": tenant_id}},
                                 ConsistentRead=True).get("Item")
    return plain({k: _de.deserialize(v) for k, v in raw.items()}) if raw else None


def all_tenants() -> list[dict]:
    items = []
    for page in c("dynamodb").get_paginator("scan").paginate(TableName="tenants", ConsistentRead=True):
        items += [plain({k: _de.deserialize(v) for k, v in raw.items()}) for raw in page["Items"]]
    return items


def resources(record: dict, cell: str | None = None) -> dict:
    """The tenant's resource entries by kind. Works for the flat record and for one keyed by cell."""
    found = (record or {}).get("resources") or {}
    cell = cell or (record or {}).get("cell")
    if isinstance(found.get(cell), dict) and not any(kind in found for kind in RECORD_FIELDS):
        return found[cell]
    if cell in ("a", "b") and found and all(k in ("a", "b") for k in found):
        return found.get(cell) or {}
    return found


def res(record: dict, kind: str, cell: str | None = None) -> dict:
    return resources(record, cell).get(kind) or {}


def state_of(tenant_id: str) -> str | None:
    record = tenant(tenant_id)
    return record.get("state") if record else None


def wait_state(tenant_id: str, state: str, timeout: float = 60, what: str | None = None) -> dict:
    ag.wait_until(lambda: state_of(tenant_id) == state, timeout,
                  what or f"tenant {tenant_id} to become {state} (it is {state_of(tenant_id)})", interval=0.5)
    return tenant(tenant_id)


def create(tenant_id: str | None = None, *, tier: str = "basic", request_id: str | None = None,
           name: str | None = None):
    body = {"name": name or f"Grader {uuid.uuid4().hex[:6]}", "tier": tier}
    if tenant_id:
        body["tenant_id"] = tenant_id
    if request_id:
        body["request_id"] = request_id
    return call("POST", "/tenants", body)


def provision(tier: str = "basic", timeout: float = 60) -> dict:
    """A new active tenant, created through the API. pytest.fail if it does not become active."""
    tenant_id = new_tenant_id()
    status, answer = create(tenant_id, tier=tier)
    if status not in (200, 202):
        pytest.fail(f"POST /tenants for a new tenant answered {status} {answer}")
    return wait_state(tenant_id, "active", timeout)


# --- jobs ------------------------------------------------------------------------------------------

def key_value(record: dict) -> str:
    return c("apigateway").get_api_key(apiKey=res(record, "api_key")["id"], includeValue=True)["value"]


def submit(record: dict, job_id: str, value: str = "", work_ms: int = 0, key: str | None = None):
    payload = {"value": value}
    if work_ms:
        payload["work_ms"] = work_ms
    return call("POST", f"/tenants/{record['tenant_id']}/jobs", {"job_id": job_id, "payload": payload},
                key=key or key_value(record))


def send_direct(record: dict, job_id: str, value: str = "", work_ms: int = 0) -> None:
    """Put a job on the tenant's recorded queue as tf-control would (grader-only identity)."""
    payload = {"value": value}
    if work_ms:
        payload["work_ms"] = work_ms
    c("sqs").send_message(QueueUrl=res(record, "queue")["url"], MessageBody=json.dumps(
        {"job_id": job_id, "tenant_id": record["tenant_id"], "payload": payload, "submitted_at": time.time()}))


def result(tenant_id: str, job_id: str) -> dict | None:
    raw = c("dynamodb").get_item(TableName="tenant_data", ConsistentRead=True, Key={
        "pk": {"S": f"TENANT#{tenant_id}"}, "sk": {"S": f"JOB#{job_id}"}}).get("Item")
    return plain({k: _de.deserialize(v) for k, v in raw.items()}) if raw else None


def data_items(tenant_id: str) -> list[dict]:
    items = []
    for page in c("dynamodb").get_paginator("query").paginate(
            TableName="tenant_data", ConsistentRead=True, KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": {"S": f"TENANT#{tenant_id}"}}):
        items += [plain({k: _de.deserialize(v) for k, v in raw.items()}) for raw in page["Items"]]
    return items


def wait_results(tenant_id: str, job_ids: list[str], timeout: float = 60, what: str = "") -> dict[str, dict]:
    def ready():
        found = {job: result(tenant_id, job) for job in job_ids}
        return found if all(found.values()) else None
    return ag.wait_until(ready, timeout, what or f"results of {len(job_ids)} job(s) of tenant {tenant_id}")


def queue_depth(url: str) -> tuple[int, int]:
    """(waiting, in flight) of a queue."""
    attributes = c("sqs").get_queue_attributes(QueueUrl=url, AttributeNames=[
        "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return int(attributes["ApproximateNumberOfMessages"]), int(attributes["ApproximateNumberOfMessagesNotVisible"])


def run_job(record: dict, timeout: float = 60) -> dict:
    """Submit one job through the API with the tenant's key and wait for its result."""
    job_id = f"g-{uuid.uuid4().hex[:10]}"
    status, answer = submit(record, job_id, value=f"v-{job_id}")
    if status != 202:
        pytest.fail(f"POST /tenants/{record['tenant_id']}/jobs with the tenant's key answered {status} {answer}")
    return wait_results(record["tenant_id"], [job_id], timeout)[job_id]


# --- what exists in the account for a tenant, found by name (never from the record) --------------------

def census(tenant_id: str) -> dict[str, list]:
    found: dict[str, list] = {}
    urls = []
    for page in c("sqs").get_paginator("list_queues").paginate(QueueNamePrefix=f"t-{tenant_id}-"):
        urls += page.get("QueueUrls", [])
    found["queue"] = sorted(url.rsplit("/", 1)[-1] for url in urls)
    mappings = []
    for page in c("lambda").get_paginator("list_event_source_mappings").paginate():
        mappings += [m for m in page.get("EventSourceMappings", [])
                     if f":t-{tenant_id}-" in (m.get("EventSourceArn") or "")]
    found["mapping"] = sorted(m["UUID"] for m in mappings)
    names = []
    # The tenant's parameters in either cell: /tf/tenants/<id>/ in cell a, /tf/tenants/b/<id>/ in cell b.
    for path in (f"/tf/tenants/{tenant_id}/", f"/tf/tenants/b/{tenant_id}/"):
        for page in c("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, Recursive=True):
            names += [p["Name"] for p in page["Parameters"]]
    found["parameters"] = sorted(names)
    secrets = []
    for page in c("secretsmanager").get_paginator("list_secrets").paginate(IncludePlannedDeletion=True):
        secrets += [s for s in page.get("SecretList", []) if s["Name"].startswith(f"tf/{tenant_id}/")]
    found["secret"] = sorted(s["Name"] + (" (scheduled for deletion)" if s.get("DeletedDate") else "") for s in secrets)
    roles = []
    for page in c("iam").get_paginator("list_roles").paginate():
        roles += [r["RoleName"] for r in page["Roles"] if r["RoleName"].startswith(f"tf-{tenant_id}-")]
    found["role"] = sorted(roles)
    keys = []
    for page in c("apigateway").get_paginator("get_api_keys").paginate(nameQuery=f"t-{tenant_id}-"):
        keys += [k["id"] for k in page.get("items", [])]
    found["api_key"] = sorted(keys)
    aliases = []
    for page in c("kms").get_paginator("list_aliases").paginate():
        aliases += [a["AliasName"] for a in page["Aliases"] if a["AliasName"].startswith(f"alias/tf-{tenant_id}")]
    found["kms_alias"] = sorted(aliases)
    return found


def alias_target(alias: str) -> str | None:
    for page in c("kms").get_paginator("list_aliases").paginate():
        for entry in page["Aliases"]:
            if entry["AliasName"] == alias:
                return entry.get("TargetKeyId")
    return None


def key_state(key_id: str) -> str:
    try:
        return c("kms").describe_key(KeyId=key_id)["KeyMetadata"]["KeyState"]
    except Exception as exc:  # noqa: BLE001
        return f"unknown ({code(exc)})"


def queue_key(url: str) -> str:
    return c("sqs").get_queue_attributes(QueueUrl=url, AttributeNames=["KmsMasterKeyId"]).get("Attributes", {}).get("KmsMasterKeyId", "")


def check_key(record: dict) -> list[str]:
    """Problems with a tenant's own encryption key and its use (the tenant must record a kms_key)."""
    entries, problems = resources(record), []
    key = entries.get("kms_key") or {}
    missing = [f for f in ("key_id", "arn", "alias") if not key.get(f)]
    if missing:
        return [f"record: resources.kms_key lacks {', '.join(missing)} (it is {key!r})"]
    if not key["alias"].startswith(f"alias/tf-{record['tenant_id']}"):
        problems.append(f"the key alias is {key['alias']}")
    if alias_target(key["alias"]) != key["key_id"]:
        problems.append(f"alias {key['alias']} points at {alias_target(key['alias'])}, the record says {key['key_id']}")
    if key_state(key["key_id"]) != "Enabled":
        problems.append(f"the tenant's key is {key_state(key['key_id'])}")
    for label in ("url", "dlq_url"):
        used = queue_key(entries["queue"][label])
        if used != key["arn"]:
            problems.append(f"queue {entries['queue'][label].rsplit('/', 1)[-1]} uses key {used or 'none'}, not the tenant's key")
    used = c("secretsmanager").describe_secret(SecretId=entries["secret"]["arn"]).get("KmsKeyId", "")
    if used != key["arn"]:
        problems.append(f"the tenant's secret uses key {used or 'none'}, not the tenant's key")
    return problems


def role_policy(record: dict) -> dict:
    """The policy attached to the tenant's role, as IAM returns it."""
    name = res(record, "role").get("name") or "missing-role"
    try:
        return c("iam").get_role_policy(RoleName=name, PolicyName="tenant-access")["PolicyDocument"]
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"role {name} has no tenant-access policy: {exc!r}")


def strip_kind(record: dict, kind: str) -> None:
    """Remove one kind's entry from a tenant's record (grader-only identity)."""
    found = record.get("resources") or {}
    cell = record.get("cell")
    keyed = isinstance(found.get(cell), dict) and not any(k in found for k in RECORD_FIELDS)
    names = {"#r": "resources", "#k": kind}
    path = "#r.#k"
    if keyed:
        names["#c"], path = cell, "#r.#c.#k"
    c("dynamodb").update_item(TableName="tenants", Key={"tenant_id": {"S": record["tenant_id"]}},
                              UpdateExpression=f"REMOVE {path}", ExpressionAttributeNames=names)


def plans_of_key(key_id: str) -> list[str]:
    plans = []
    for page in c("apigateway").get_paginator("get_usage_plans").paginate():
        for plan in page.get("items", []):
            for keys in c("apigateway").get_paginator("get_usage_plan_keys").paginate(usagePlanId=plan["id"]):
                if any(k["id"] == key_id for k in keys.get("items", [])):
                    plans.append(plan["id"])
    return plans


def check_whole(record: dict) -> list[str]:
    """Problems with an active tenant on its own queue: one of each resource, and a record that names
    exactly what exists. Empty when the tenant is whole."""
    tenant_id, problems = record["tenant_id"], []
    live = census(tenant_id)
    entries = resources(record)
    for kind, fields in RECORD_FIELDS.items():
        missing = [f for f in fields if not (entries.get(kind) or {}).get(f)]
        if missing:
            problems.append(f"record: resources.{kind} lacks {', '.join(missing)} (it is {entries.get(kind)!r})")
    if problems:
        return problems
    if len(live["queue"]) != 2:
        problems.append(f"expected a jobs queue and its dead-letter queue, found {live['queue']}")
    recorded_queues = sorted(entries["queue"][k].rsplit("/", 1)[-1] for k in ("url", "dlq_url"))
    if recorded_queues != live["queue"]:
        problems.append(f"record names queues {recorded_queues}; the account has {live['queue']}")
    if live["mapping"] != [entries["mapping"]["uuid"]]:
        problems.append(f"record names mapping {entries['mapping']['uuid']}; the tenant's queues have {live['mapping']}")
    if len(live["parameters"]) < 14:
        problems.append(f"expected at least 14 parameters under the tenant's path, found {len(live['parameters'])}")
    if live["secret"] != [entries["secret"]["name"]]:
        problems.append(f"record names secret {entries['secret']['name']}; the account has {live['secret']}")
    if live["role"] != [entries["role"]["name"]]:
        problems.append(f"record names role {entries['role']['name']}; the account has {live['role']}")
    if live["api_key"] != [entries["api_key"]["id"]]:
        problems.append(f"record names API key {entries['api_key']['id']}; keys named for the tenant: {live['api_key']}")
    else:
        plans = plans_of_key(entries["api_key"]["id"])
        if plans != [entries["api_key"]["usage_plan_id"]]:
            problems.append(f"the API key is in usage plans {plans}; the record says {entries['api_key']['usage_plan_id']}")
    return problems


# --- fault drills, state machines, events --------------------------------------------------------------

def drill(tenant_id: str, **spec) -> None:
    spec.setdefault("mode", "fail")
    spec.setdefault("times", 1)
    spec.setdefault("at", "after" if spec.get("kind") else "before")
    spec.setdefault("kind", None)
    c("ssm").put_parameter(Name=f"/tf/faults/{tenant_id}", Value=json.dumps(spec), Type="String", Overwrite=True)


def drill_left(tenant_id: str) -> int | None:
    try:
        return int(json.loads(c("ssm").get_parameter(Name=f"/tf/faults/{tenant_id}")["Parameter"]["Value"])["times"])
    except Exception:  # noqa: BLE001
        return None


def clear_drill(tenant_id: str) -> None:
    try:
        c("ssm").delete_parameter(Name=f"/tf/faults/{tenant_id}")
    except Exception:  # noqa: BLE001
        pass


def machine_arn(name: str) -> str:
    return f"arn:aws:states:{ag.REGION}:{ACCOUNT}:stateMachine:{name}"


def executions_for(machine: str, tenant_id: str) -> list[dict]:
    """Executions of `machine` whose input names the tenant."""
    sfn, found = c("stepfunctions"), []
    try:
        pages = list(sfn.get_paginator("list_executions").paginate(stateMachineArn=machine_arn(machine)))
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"cannot list executions of {machine}: {exc!r}")
    for page in pages:
        for execution in page["executions"]:
            described = sfn.describe_execution(executionArn=execution["executionArn"])
            try:
                if json.loads(described.get("input") or "{}").get("tenant_id") == tenant_id:
                    found.append(described)
            except ValueError:
                continue
    return found


def run_machine(machine: str, payload: dict, timeout: float = 90) -> dict:
    """Start an execution with a new name and wait for it to end; returns describe_execution."""
    sfn = c("stepfunctions")
    try:
        arn = sfn.start_execution(stateMachineArn=machine_arn(machine), name=f"grader-{uuid.uuid4().hex}",
                                  input=json.dumps(payload))["executionArn"]
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"cannot start {machine}: {exc!r}")
    return ag.wait_until(lambda: (lambda d: d if d["status"] != "RUNNING" else None)(
        sfn.describe_execution(executionArn=arn)), timeout, f"the {machine} execution to end", interval=0.5)


class EventTap:
    """Collects what is published on tf-bus from now on, in a queue of the grader's own."""

    def __init__(self):
        name = f"grader-tap-{uuid.uuid4().hex[:10]}"
        self.name, self.seen = name, {}
        self.url = c("sqs").create_queue(QueueName=name)["QueueUrl"]
        arn = c("sqs").get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        c("events").put_rule(Name=name, EventBusName="tf-bus", State="ENABLED",
                             EventPattern=json.dumps({"source": [{"prefix": "tenantforge."}]}))
        c("events").put_targets(Rule=name, EventBusName="tf-bus", Targets=[{"Id": "tap", "Arn": arn}])

    def _pull(self) -> None:
        for _ in range(20):
            messages = c("sqs").receive_message(QueueUrl=self.url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", [])
            if not messages:
                return
            for message in messages:
                try:
                    self.seen[message["MessageId"]] = json.loads(message["Body"])
                except ValueError:
                    pass
            c("sqs").delete_message_batch(QueueUrl=self.url, Entries=[
                {"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(messages)])

    def events(self, tenant_id: str, detail_type: str = "TenantStateChanged") -> list[dict]:
        """Details of the events seen so far for the tenant, oldest first."""
        self._pull()
        details = [e["detail"] for e in self.seen.values()
                   if e.get("detail-type") == detail_type and (e.get("detail") or {}).get("tenant_id") == tenant_id]
        return sorted(details, key=lambda d: d.get("version", 0))

    def moves(self, tenant_id: str) -> list[tuple]:
        return [(d.get("from"), d.get("to")) for d in self.events(tenant_id)]

    def close(self) -> None:
        for call_ in (lambda: c("events").remove_targets(Rule=self.name, EventBusName="tf-bus", Ids=["tap"]),
                      lambda: c("events").delete_rule(Name=self.name, EventBusName="tf-bus"),
                      lambda: c("sqs").delete_queue(QueueUrl=self.url)):
            try:
                call_()
            except Exception:  # noqa: BLE001
                pass


# --- the repository and its tool -------------------------------------------------------------------------

def verify(tree=None) -> tuple[int, str]:
    return ag.run_tool(TOOL, "verify", tree=tree)


def run_live(*args: str, timeout: float = 150) -> tuple[int, str]:
    """Run `bin/tfctl <args>` as `nobody` on a private copy of the grading tree, with the builder's
    key (what the engineer who made the change has), and return (exit code, output)."""
    parser = configparser.ConfigParser()
    parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    work = ag.repo_copy()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_ACCESS_KEY_ID": parser["default"]["aws_access_key_id"],
           "AWS_SECRET_ACCESS_KEY": parser["default"]["aws_secret_access_key"],
           "AWS_DEFAULT_REGION": ag.REGION, "AWS_ENDPOINT_URL": ag.ENDPOINT}
    try:
        return ag.run_as_nobody(["python3", "-B", f"bin/{TOOL}", *args], cwd=work, env=env, timeout=timeout)
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def code_mismatches() -> list[str]:
    """Functions whose deployed code is not what the repository packages."""
    wrong = []
    for function, directory in FUNCTIONS.items():
        try:
            if not ag.function_code_matches(function, ag.package_service(ag.repo(), directory, shared=SHARED_DIRS)):
                wrong.append(function)
        except Exception as exc:  # noqa: BLE001
            wrong.append(f"{function} ({exc!r})")
    return wrong


def plant(tree, relative: str, text: str) -> None:
    path = tree / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o644)
