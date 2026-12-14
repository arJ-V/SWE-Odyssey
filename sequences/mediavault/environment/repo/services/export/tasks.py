"""The steps of ExportMachine (services/export/machine.asl.json), one function each.

    plan     the tenant's shown assets, in pages of PAGE_SIZE ids written to the export's .work/;
             answers the page numbers, which the machine maps over
    copy     one page: each asset's record and files (fetch.py), its line in a part of the export
    seal     the manifest: every part with its SHA-256, the counts; status `complete`
    abandon  status `failed`, with the error the machine caught

What travels through the machine is the tenant, the export id and page numbers; records and files
are read where they are needed and written to the bucket (docs/adr/0005-pointers-not-payloads.md
says why). Every step can run again after a partial run: it writes the same names with the same
content, so the machine retries a step that failed for a transient reason without harm.
"""

from __future__ import annotations

import hashlib
import json
import time

import fetch
import layout
import selection
import store
from common import assets, aws, config, ddb, tenants

PAGE_SIZE = 25
MANIFEST_FORMAT = 1
# Delivery answers for which a file is left out of an export and said so, rather than stopping it.
WITHHELD = {409: "not_ready", 410: "gone"}


class ExportError(Exception):
    """The export cannot be completed as asked; the machine records why and stops."""


def _tenant(tenant_id: str) -> dict:
    tenant = tenants.get(tenant_id)
    if tenant is None:
        raise ExportError(f"no tenant {tenant_id}")
    return tenant


def _status(base: str, tenant: dict, **fields) -> dict:
    current = store.get_json(layout.status(base)) or {}
    current.update(fields, updated_at=int(time.time()))
    store.put_json(layout.status(base), current, tenant)
    return current


def _shown_ids(tenant_id: str) -> list[str]:
    """Ids of the tenant's assets the export includes, in id order (keys and state only)."""
    args = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                ProjectionExpression="asset_id, #s", ExpressionAttributeNames={"#t": "tenant_id", "#s": "state"},
                ExpressionAttributeValues={":t": {"S": tenant_id}})
    found = []
    while True:
        page = aws.dynamodb().query(**args)
        found += [r["asset_id"] for r in map(ddb.from_item, page.get("Items", [])) if selection.shown(r)]
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def plan(event: dict) -> dict:
    tenant_id, export_id = event["tenant_id"], event["export_id"]
    tenant, base = _tenant(tenant_id), layout.root(tenant_id, export_id)
    ids = _shown_ids(tenant_id)
    pages = [ids[i:i + PAGE_SIZE] for i in range(0, len(ids), PAGE_SIZE)]
    for number, page in enumerate(pages):
        store.put_json(layout.page(base, number), {"asset_ids": page}, tenant)
    _status(base, tenant, tenant_id=tenant_id, export_id=export_id, state="running", planned=len(ids), pages=len(pages))
    return {"pages": list(range(len(pages)))}


def _copy_file(item: selection.File, record: dict, tenant: dict, base: str) -> dict:
    status, answer = fetch.ask(record["tenant_id"], record["asset_id"], item.kind)
    if status in WITHHELD:
        return {"kind": item.kind, "withheld": answer.get("error") or WITHHELD[status]}
    if status != 200:
        raise ExportError(f"{record['asset_id']} {item.kind}: delivery answered {status} "
                          f"{answer.get('error', '')}".rstrip())
    data, digest = fetch.download(answer["url"], f"{record['asset_id']} {item.kind}")
    path = layout.file_path(item.key, record["tenant_id"])
    content_type = answer.get("content_type") or item.content_type
    store.put(base + path, data, tenant, content_type)
    return {"kind": item.kind, "path": path, "size": len(data), "sha256": digest, "content_type": content_type}


def copy(event: dict) -> dict:
    tenant_id, export_id, number = event["tenant_id"], event["export_id"], int(event["page"])
    tenant, base = _tenant(tenant_id), layout.root(tenant_id, export_id)
    page = store.get_json(layout.page(base, number))
    if page is None:
        raise ExportError(f"page {number} of {export_id} is missing")
    lines, copied = [], {}
    for asset_id in page["asset_ids"]:
        record = assets.get(tenant_id, asset_id)
        if not selection.shown(record):
            continue                     # deleted (or purged) since the plan: not exported
        entry = {"asset": selection.exported(record), "files": [], "withheld": []}
        for item in selection.files(record):
            # a file two records name is copied once per page; the manifest lists it under both
            done = copied.get(item.key) or _copy_file(item, record, tenant, base)
            if "withheld" in done:
                entry["withheld"].append(done)
                continue
            copied[item.key] = done
            entry["files"].append(dict(done, kind=item.kind))
        lines.append(json.dumps(entry, sort_keys=True, separators=(",", ":")))
    data = ("\n".join(lines) + "\n").encode() if lines else b""
    store.put(base + layout.part(number), data, tenant, "application/x-ndjson")
    return {"page": number, "status": "ok"}


def seal(event: dict) -> dict:
    tenant_id, export_id = event["tenant_id"], event["export_id"]
    tenant, base = _tenant(tenant_id), layout.root(tenant_id, export_id)
    status = store.get_json(layout.status(base)) or {}
    parts, paths, total_assets, withheld = [], {}, 0, 0
    for name in store.names(layout.parts(base)):
        data = store.get(name) or b""
        entries = [json.loads(line) for line in data.decode().splitlines() if line]
        for entry in entries:
            withheld += len(entry["withheld"])
            for item in entry["files"]:
                paths[item["path"]] = item["size"]
        total_assets += len(entries)
        parts.append({"path": name[len(base):], "assets": len(entries), "size": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()})
    if len(parts) != status.get("pages", len(parts)):
        raise ExportError(f"{export_id}: {len(parts)} parts for {status.get('pages')} pages")
    finished = int(time.time())
    manifest = {"format": MANIFEST_FORMAT, "tenant_id": tenant_id, "export_id": export_id,
                "started_at": status.get("started_at"), "finished_at": finished,
                "assets": total_assets, "files": len(paths), "bytes": sum(paths.values()),
                "withheld": withheld, "parts": parts}
    store.put_json(layout.manifest(base), manifest, tenant)
    store.remove(store.names(layout.work(base)))
    _status(base, tenant, state="complete", finished_at=finished, assets=total_assets, files=len(paths),
            bytes=sum(paths.values()), withheld=withheld)
    return {"status": "complete"}


def abandon(event: dict) -> dict:
    tenant_id, export_id = event["tenant_id"], event["export_id"]
    tenant = tenants.get(tenant_id) or {"tenant_id": tenant_id}
    failure = event.get("failure") or {}
    cause = failure.get("Cause") or ""
    try:                                 # a Lambda error's cause is JSON with the message in it
        cause = json.loads(cause).get("errorMessage", cause)
    except (ValueError, AttributeError):
        pass
    _status(layout.root(tenant_id, export_id), tenant, state="failed", finished_at=int(time.time()),
            error=failure.get("Error") or "unknown", cause=str(cause)[:1000])
    return {"status": "failed"}


TASKS = {"plan": plan, "copy": copy, "seal": seal, "abandon": abandon}
