"""tf-worker: runs jobs from the tenants' queues and stores each result in tenant_data.

A job message is {"job_id", "tenant_id", "payload": {"value": ..., "work_ms": n}, "submitted_at"}.
The result item is (pk TENANT#<id>, sk JOB#<job_id>) with the output, its signature, the tenant's
run sequence number and how many times the job ran. The function answers with a partial batch
response, so one bad message does not send its batch back.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

from common import aws, config
from common.log import log
from tenancy import access, names, registry
from tenancy.handlers import parameters

MAX_WORK_MS = 8000


class Rejected(Exception):
    """The message is not a job this worker may run."""


def tenant_for(record: dict, job: dict) -> dict:
    source = record.get("eventSourceARN", "")
    if source.rsplit(":", 1)[-1] == config.SHARED_QUEUE:
        # Early tenants share one queue: the sender names the tenant in a message attribute.
        attribute = (record.get("messageAttributes") or {}).get("tenant_id") or {}
        tenant = registry.require(attribute.get("stringValue") or "")
        if tenant.get("queue_mode") != "shared":
            raise Rejected(f"tenant {tenant['tenant_id']} is not on the shared queue")
        return tenant
    tenant = registry.require(job.get("tenant_id") or "")
    if (tenant["resources"].get("queue") or {}).get("arn") != source:
        raise Rejected(f"{source} is not the queue of tenant {tenant['tenant_id']}")
    return tenant


def authorize(tenant: dict) -> None:
    """Every call made for the tenant below must be allowed by the tenant's own role policy."""
    resources = tenant["resources"]
    if (resources.get("role") or {}).get("mode") == "shared":
        return
    policy = access.tenant_policy(tenant)
    region, account = resources["queue"]["arn"].split(":")[3:5]
    for action in ("sqs:ReceiveMessage", "sqs:DeleteMessage"):
        access.authorize(policy, action, resources["queue"]["arn"])
    access.authorize(policy, "ssm:GetParametersByPath",
                     names.parameter_arn(region, account, resources["parameters"]["path"]))
    access.authorize(policy, "secretsmanager:GetSecretValue", resources["secret"]["arn"])


def run(job: dict, settings: dict) -> str:
    payload = job.get("payload") or {}
    work_ms = min(int(payload.get("work_ms", settings.get("jobs/default_work_ms", 0))),
                  int(settings.get("jobs/max_work_ms", MAX_WORK_MS)), MAX_WORK_MS)
    if work_ms > 0:
        time.sleep(work_ms / 1000)
    prefix = settings.get("jobs/result_prefix", "")
    return ("" if prefix == "-" else prefix) + str(payload.get("value", ""))


def store(tenant: dict, job: dict, output: str, signature: str) -> None:
    ddb = aws.client("dynamodb")
    pk = {"S": names.data_key(tenant["tenant_id"])}
    sequence = ddb.update_item(
        TableName=config.DATA_TABLE, Key={"pk": pk, "sk": {"S": "COUNTER"}},
        UpdateExpression="ADD n :one", ExpressionAttributeValues={":one": {"N": "1"}},
        ReturnValues="UPDATED_NEW")["Attributes"]["n"]["N"]
    ddb.update_item(
        TableName=config.DATA_TABLE, Key={"pk": pk, "sk": {"S": f"JOB#{job['job_id']}"}},
        UpdateExpression="SET job_id = :job, #output = :output, signature = :signature, run_seq = :seq, "
                         "completed_at = :now ADD runs :one",
        ExpressionAttributeNames={"#output": "output"},
        ExpressionAttributeValues={":job": {"S": job["job_id"]}, ":output": {"S": output},
                                   ":signature": {"S": signature}, ":seq": {"N": sequence},
                                   ":now": {"N": str(int(time.time()))}, ":one": {"N": "1"}})


def process(record: dict) -> None:
    job = json.loads(record["body"])
    tenant = tenant_for(record, job)
    authorize(tenant)
    resources = tenant["resources"]
    settings = parameters.read(resources["parameters"]["path"])
    key = aws.client("secretsmanager").get_secret_value(SecretId=resources["secret"]["arn"])["SecretString"]
    output = run(job, settings)
    signature = hmac.new(key.encode(), f"{job['job_id']}:{output}".encode(), hashlib.sha256).hexdigest()
    store(tenant, job, output, signature)
    log("job_done", tenant_id=tenant["tenant_id"], job_id=job["job_id"])


def lambda_handler(event, context):
    failures = []
    for record in event.get("Records", []):
        try:
            process(record)
        except Exception as exc:  # noqa: BLE001 - report the message, keep the rest of the batch
            log("job_failed", message_id=record.get("messageId"), error=f"{type(exc).__name__}: {exc}")
            failures.append({"itemIdentifier": record.get("messageId")})
    return {"batchItemFailures": failures}
