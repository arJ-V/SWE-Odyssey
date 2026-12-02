#!/usr/bin/env python3
"""Submit a job for a tenant through ControlAPI, with the tenant's own API key.

    tools/submit_job.py TENANT_ID [--value TEXT] [--work-ms N] [--job-id ID] [--count N] [--wait]

--wait polls tenant_data until the result is stored and prints it.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import _api
from common import aws, config
from tenancy import names


def result(tenant_id: str, job_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(
        TableName=config.DATA_TABLE, Key={"pk": {"S": names.data_key(tenant_id)}, "sk": {"S": f"JOB#{job_id}"}},
        ConsistentRead=True).get("Item")
    return {k: next(iter(v.values())) for k, v in item.items()} if item else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tenant")
    parser.add_argument("--value", default="hello")
    parser.add_argument("--work-ms", type=int, default=0)
    parser.add_argument("--job-id")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    status, tenant = _api.call("GET", f"/tenants/{args.tenant}")
    if status != 200:
        print(f"GET /tenants/{args.tenant} -> {status} {tenant}", file=sys.stderr)
        return 1
    key = _api.api_key_value(tenant)
    submitted = []
    for index in range(args.count):
        body = {"payload": {"value": args.value, "work_ms": args.work_ms}}
        if args.job_id:
            body["job_id"] = args.job_id if args.count == 1 else f"{args.job_id}-{index + 1}"
        status, answer = _api.call("POST", f"/tenants/{args.tenant}/jobs", body, api_key=key)
        print(f"POST /tenants/{args.tenant}/jobs -> {status} {json.dumps(answer)}")
        if status != 202:
            return 1
        submitted.append(answer["job_id"])
    if args.wait:
        deadline = time.time() + 60
        pending = list(submitted)
        while pending and time.time() < deadline:
            for job_id in list(pending):
                stored = result(args.tenant, job_id)
                if stored:
                    print(json.dumps(stored))
                    pending.remove(job_id)
            time.sleep(1)
        if pending:
            print(f"no result after 60s for: {', '.join(pending)}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
