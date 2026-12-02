"""mapping: the event source mapping that feeds the tenant's jobs queue to the cell's worker."""

from __future__ import annotations

from common import aws
from tenancy import cells
from tenancy.handlers import SHARED, entry, is_shared


def ensure(tenant: dict) -> dict:
    if is_shared(tenant):
        return dict(SHARED)
    settings = cells.settings(tenant["cell"])
    queue = tenant["resources"]["queue"]
    created = aws.client("lambda").create_event_source_mapping(
        FunctionName=settings["worker-function"], EventSourceArn=queue["arn"],
        BatchSize=int(settings["batch-size"]), FunctionResponseTypes=["ReportBatchItemFailures"])
    return {"uuid": created["UUID"], "function": settings["worker-function"]}


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "mapping")
    if not recorded:
        return {"state": "unrecorded", "detail": "no mapping recorded"}
    if recorded.get("mode") == "shared":
        return {"state": "ok", "detail": "on the shared queue"}
    try:
        live = aws.client("lambda").get_event_source_mapping(UUID=recorded["uuid"])
    except Exception as exc:
        if aws.error_code(exc) != "ResourceNotFoundException":
            raise
        return {"state": "missing", "detail": f"mapping {recorded['uuid']} is gone"}
    return {"state": "ok", "detail": f"{recorded['uuid']} {live.get('State')}"}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
