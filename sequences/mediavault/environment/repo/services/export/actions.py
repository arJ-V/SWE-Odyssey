"""Operator actions on exports (docs/runbooks/export.md). Each names one tenant: there is no action
over every tenant's exports.

    start   start an export of the tenant (one at a time per tenant)
    status  an export's status, and its execution's
    list    the tenant's exports, newest first
    link    a time-limited link to a complete export's manifest, to hand to the customer
    verify  read a complete export back against its manifest (sizes; with "deep", checksums)
"""

from __future__ import annotations

import hashlib
import json
import time

import layout
import store
from common import aws, tenants

MACHINE = "ExportMachine"
LINK_SECONDS = 3600
LISTED = 20
MAX_PROBLEMS = 20


class OperatorError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _machine_arn() -> str:
    return aws.machine_arn(MACHINE)


def execution_name(tenant_id: str, export_id: str) -> str:
    return "-".join(("export", tenant_id, export_id))


def _tenant(event: dict) -> dict:
    tenant_id = event.get("tenant_id")
    try:
        layout.check(tenant_id, event.get("export_id") if "export_id" in event else None)
    except layout.BadName as exc:
        raise OperatorError("bad_request", str(exc)) from exc
    tenant = tenants.get(tenant_id)
    if tenant is None:
        raise OperatorError("unknown_tenant", f"no tenant {tenant_id}")
    return tenant


def _running(tenant_id: str) -> list[str]:
    prefix = execution_name(tenant_id, "")
    found = []
    pages = aws.client("stepfunctions").get_paginator("list_executions").paginate(
        stateMachineArn=_machine_arn(), statusFilter="RUNNING")
    for page in pages:
        found += [e["name"][len(prefix):] for e in page["executions"] if e["name"].startswith(prefix)]
    return found


def start(event: dict) -> dict:
    tenant = _tenant(event)
    tenant_id = tenant["tenant_id"]
    running = _running(tenant_id)
    if running:
        raise OperatorError("export_running", f"{tenant_id} has an export running: {', '.join(running)}")
    export_id = layout.new_export_id()
    base = layout.root(tenant_id, export_id)
    store.put_json(layout.status(base), {"tenant_id": tenant_id, "export_id": export_id, "state": "queued",
                                         "started_at": int(time.time()), "reason": event.get("reason")}, tenant)
    execution = aws.client("stepfunctions").start_execution(
        stateMachineArn=_machine_arn(), name=execution_name(tenant_id, export_id),
        input=json.dumps({"tenant_id": tenant_id, "export_id": export_id}))["executionArn"]
    return {"tenant_id": tenant_id, "export_id": export_id, "execution": execution}


def _execution_status(tenant_id: str, export_id: str) -> str | None:
    arn = _machine_arn().replace(":stateMachine:", ":execution:") + ":" + execution_name(tenant_id, export_id)
    try:
        return aws.client("stepfunctions").describe_execution(executionArn=arn)["status"]
    except Exception:  # noqa: BLE001 - an execution past its history window, or never started
        return None


def status(event: dict) -> dict:
    tenant = _tenant(event)
    if "export_id" not in event:
        raise OperatorError("bad_request", "status needs an export_id")
    current = store.get_json(layout.status(layout.root(tenant["tenant_id"], event["export_id"])))
    if current is None:
        raise OperatorError("unknown_export", f"{tenant['tenant_id']} has no export {event['export_id']}")
    execution = _execution_status(tenant["tenant_id"], event["export_id"])
    if current.get("state") in ("queued", "running") and execution in ("FAILED", "TIMED_OUT", "ABORTED"):
        current["state"] = "failed"          # stopped without its abandon step (aborted by hand)
    return dict(current, execution=execution)


def listing(event: dict) -> dict:
    tenant = _tenant(event)
    found = []
    for folder in store.folders(layout.tenant_root(tenant["tenant_id"])):
        current = store.get_json(layout.status(folder)) or {"export_id": layout.export_of(folder), "state": "unknown"}
        found.append({name: current.get(name) for name in
                      ("export_id", "state", "started_at", "finished_at", "assets", "files", "bytes", "withheld")})
    found.sort(key=lambda e: e["export_id"], reverse=True)
    return {"tenant_id": tenant["tenant_id"], "exports": found[:LISTED], "more": max(0, len(found) - LISTED)}


def _complete(event: dict) -> tuple[str, dict]:
    tenant = _tenant(event)
    if "export_id" not in event:
        raise OperatorError("bad_request", "this action needs an export_id")
    base = layout.root(tenant["tenant_id"], event["export_id"])
    manifest = store.get_json(layout.manifest(base))
    if manifest is None:
        raise OperatorError("not_complete", f"{event['export_id']} has no manifest (see status)")
    return base, manifest


def link(event: dict) -> dict:
    base, manifest = _complete(event)
    return {"export_id": manifest["export_id"], "url": store.link(layout.manifest(base), LINK_SECONDS),
            "expires_in": LINK_SECONDS, "assets": manifest["assets"], "files": manifest["files"]}


def verify(event: dict) -> dict:
    """Every part matches the manifest, and every file a part lists is there with its size (with
    `deep`, also its SHA-256). Answers counts and the first problems found."""
    base, manifest = _complete(event)
    deep, problems, files = bool(event.get("deep")), [], 0
    for part in manifest["parts"]:
        data = store.get(base + part["path"])
        if data is None or hashlib.sha256(data).hexdigest() != part["sha256"]:
            problems.append(f"{part['path']}: missing or changed")
            continue
        for line in data.decode().splitlines():
            for item in json.loads(line)["files"] if line else []:
                files += 1
                name = base + item["path"]
                if deep:
                    body = store.get(name)
                    ok = body is not None and hashlib.sha256(body).hexdigest() == item["sha256"]
                else:
                    ok = store.size_of(name) == item["size"]
                if not ok:
                    problems.append(f"{item['path']}: missing or changed")
    return {"export_id": manifest["export_id"], "verified": not problems, "parts": len(manifest["parts"]),
            "files_checked": files, "deep": deep, "problems": problems[:MAX_PROBLEMS],
            "more_problems": max(0, len(problems) - MAX_PROBLEMS)}


ACTIONS = {"start": start, "status": status, "list": listing, "link": link, "verify": verify}
