#!/usr/bin/env python3
"""Create the seed tenants and their jobs (tools/seed_data/tenants.json) through ControlAPI.

Safe to repeat: a tenant that exists is left alone, and a seed job whose result is stored is not
submitted again.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import _api
from common import aws, config
from tenancy import names, registry

DATA = Path(__file__).resolve().parent / "seed_data" / "tenants.json"


def stored_jobs(tenant_id: str) -> set[str]:
    found = set()
    for page in aws.client("dynamodb").get_paginator("query").paginate(
            TableName=config.DATA_TABLE, KeyConditionExpression="pk = :pk AND begins_with(sk, :job)",
            ExpressionAttributeValues={":pk": {"S": names.data_key(tenant_id)}, ":job": {"S": "JOB#"}}):
        found |= {item["job_id"]["S"] for item in page["Items"]}
    return found


def wait(what: str, pending, timeout: float):
    deadline = time.time() + timeout
    while True:
        left = pending()
        if not left:
            return
        if time.time() > deadline:
            raise SystemExit(f"seed: timed out waiting for {what}: {left}")
        time.sleep(0.3)


def states(tenants: list[dict]) -> dict[str, str | None]:
    """Each seed tenant's state, read from the registry (cheaper than a GET per tenant per second)."""
    found = {}
    for tenant in tenants:
        item = registry.get(tenant["tenant_id"])
        found[tenant["tenant_id"]] = item["state"] if item else None
    return found


def submit_missing(tenant: dict, jobs: list[dict]) -> int:
    have = stored_jobs(tenant["tenant_id"])
    missing = [job for job in jobs if job["job_id"] not in have]
    if not missing:
        return 0
    key = _api.api_key_value(registry.require(tenant["tenant_id"]))
    for job in missing:
        status, answer = _api.call("POST", f"/tenants/{tenant['tenant_id']}/jobs", job, api_key=key)
        if status != 202:
            raise SystemExit(f"seed: job {job['job_id']} for {tenant['tenant_id']} -> {status} {answer}")
    return len(missing)


def main() -> int:
    """One tenant after the other: provisioning and the tenant's jobs then reuse the functions'
    warm instances instead of starting one per tenant."""
    seed = json.loads(DATA.read_text())
    created = submitted = 0
    known = states(seed["tenants"])
    for tenant in seed["tenants"]:
        tenant_id = tenant["tenant_id"]
        if known[tenant_id] is None:
            body = {k: tenant[k] for k in ("tenant_id", "name", "tier", "queue_mode") if k in tenant}
            body["request_id"] = f"seed-{tenant_id}"
            status, answer = _api.call("POST", "/tenants", body)
            if status != 202:
                raise SystemExit(f"seed: POST /tenants for {tenant_id} -> {status} {answer}")
            created += 1
        if known[tenant_id] != "active":
            wait(f"seed tenant {tenant_id} to become active",
                 lambda: [t for t, state in states([tenant]).items() if state != "active"], 120)
        sent = submit_missing(tenant, seed["jobs"])
        if sent:
            wait(f"the seed jobs of {tenant_id} to be processed",
                 lambda: [] if len(stored_jobs(tenant_id)) >= len(seed["jobs"]) else [tenant_id], 90)
        submitted += sent
    print(f"[seed] {len(seed['tenants'])} tenants ({created} created), {submitted} jobs submitted", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
