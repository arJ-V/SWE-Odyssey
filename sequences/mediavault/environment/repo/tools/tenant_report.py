#!/usr/bin/env python3
"""One tenant at a glance, for account management and support: the account, its library in counts,
and what the tenant set up in the features around it.

    tools/tenant_report.py --tenant t-devbox [--json]

| Section | From |
|---|---|
| account | the tenant record: name, plan, quota, the recorded usage and when it was recorded, whether it brought its own key |
| library | the tenant's assets counted by state and by media type (catalog, keys and states only) |
| search | documents in the search index (mv-indexer `stats`) |
| webhooks | endpoints by status (mv-webhooks `endpoints`) |
| exports | the latest exports (mv-export `list`) |
| analysis | stored analyses (mv-analyze `stats`) |

One tenant per run: the report is for a conversation with one customer, and nothing here lists across
tenants (tools/tenants.py is the overview). The contract and the watermark are not repeated here; the
tenant console shows them (`mvctl tenants show`). A section whose function cannot answer says so and
the rest of the report is still printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from _client import REPO  # noqa: F401  (puts the repository on the import path)
from common import aws, config, ddb, tenants

LATEST_EXPORTS = 3


def invoke(function: str, payload: dict) -> dict:
    answer = aws.client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    if answer.get("FunctionError"):
        return {"ok": False, "error": body.get("errorMessage", "function error")}
    return body


def library(tenant_id: str) -> dict:
    """Counts by state and media type, from a query that reads only those two attributes."""
    by_state: dict[str, int] = {}
    by_media: dict[str, int] = {}
    total = 0
    args = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                ExpressionAttributeNames={"#t": "tenant_id", "#s": "state", "#m": "media_type"},
                ExpressionAttributeValues={":t": {"S": tenant_id}}, ProjectionExpression="#s, #m")
    while True:
        page = aws.dynamodb().query(**args)
        for item in page.get("Items", []):
            record = ddb.from_item(item)
            total += 1
            state = record.get("state") or "unknown"
            by_state[state] = by_state.get(state, 0) + 1
            media = record.get("media_type") or "not inspected"
            by_media[media] = by_media.get(media, 0) + 1
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return {"assets": total, "by_state": dict(sorted(by_state.items())), "by_media_type": dict(sorted(by_media.items()))}


def account(tenant: dict) -> dict:
    quota, used = tenant.get("quota_bytes"), tenant.get("used_bytes")
    found = {"tenant_id": tenant["tenant_id"], "name": tenant.get("name"), "plan": tenant.get("plan"),
             "quota_bytes": quota, "used_bytes": used, "own_key": bool(tenant.get("kms_alias"))}
    if tenant.get("usage_reported_at"):
        found["usage_recorded"] = _iso(tenant["usage_reported_at"])
    if quota and used is not None:
        found["percent_used"] = round(100 * used / quota, 1)
    return found


def _iso(epoch) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(epoch)))


def search(tenant_id: str) -> dict:
    answer = invoke("mv-indexer", {"action": "stats", "tenant_id": tenant_id})
    if "documents" not in answer:
        return {"unavailable": answer.get("error") or answer.get("message") or "no answer"}
    return {"documents": answer["documents"]}


def webhooks(tenant_id: str) -> dict:
    answer = invoke("mv-webhooks", {"action": "endpoints", "tenant_id": tenant_id})
    if not answer.get("ok"):
        return {"unavailable": answer.get("error") or "no answer"}
    by_status: dict[str, int] = {}
    for endpoint in answer["endpoints"]:
        by_status[endpoint.get("status", "unknown")] = by_status.get(endpoint.get("status", "unknown"), 0) + 1
    failing = sum(1 for e in answer["endpoints"] if e.get("failing_since"))
    return {"endpoints": len(answer["endpoints"]), "by_status": by_status, "failing": failing}


def exports(tenant_id: str) -> dict:
    answer = invoke("mv-export", {"action": "list", "tenant_id": tenant_id})
    if not answer.get("ok"):
        return {"unavailable": answer.get("error") or "no answer"}
    listed = answer.get("exports") or []
    latest = [{k: e.get(k) for k in ("export_id", "state", "assets", "files") if k in e} for e in listed[:LATEST_EXPORTS]]
    return {"exports": len(listed) + int(answer.get("more") or 0), "latest": latest}


def analysis(tenant_id: str) -> dict:
    answer = invoke("mv-analyze", {"action": "stats", "tenant_id": tenant_id})
    if not answer.get("ok"):
        return {"unavailable": answer.get("error") or "no answer"}
    return {"analysed_assets": answer["items"], "older_analyzer": answer["older_analyzer"]}


SECTIONS = (("search", search), ("webhooks", webhooks), ("exports", exports), ("analysis", analysis))


def report(tenant_id: str) -> dict:
    tenant = tenants.get(tenant_id)
    if tenant is None:
        raise SystemExit(f"no tenant {tenant_id}")
    found = {"account": account(tenant), "library": library(tenant_id)}
    for name, section in SECTIONS:
        try:
            found[name] = section(tenant_id)
        except Exception as exc:  # noqa: BLE001 - one section failing does not stop the report
            found[name] = {"unavailable": f"{type(exc).__name__}: {exc}"}
    return found


def text(found: dict) -> str:
    lines = []
    for section, values in found.items():
        lines.append(section)
        for name, value in values.items():
            if isinstance(value, dict):
                value = ", ".join(f"{k} {v}" for k, v in value.items()) or "-"
            elif isinstance(value, list):
                value = "; ".join(" ".join(str(v) for v in entry.values()) for entry in value) or "-"
            lines.append(f"  {name:<16} {value}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    found = report(args.tenant)
    print(json.dumps(found, indent=1) if args.json else text(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
