"""The billing files that finance imports to invoice storage (docs/adr/0020-billing.md).

Daily: one row per tenant, its plan, quota and `used_bytes` as its tenant record holds it when the file
is made (billing never works out usage itself), with `usage_basis` (BASIS) and `usage_as_of`
(`usage_reported_at`). Monthly: a month's daily rows per tenant, with days, average and peak usage and
days over quota; prices are the invoicing system's, by plan. CSV, UTF-8, a header row, rows by tenant.
"""

from __future__ import annotations

import csv
import io
import time

# What `used_bytes` on a tenant record is: the figure the nightly usage report writes (handler.py,
# `nightly`). Billing states it in every row, so that an invoice can be traced to its source.
BASIS = "usage_report"

DAILY_COLUMNS = ("date", "tenant_id", "name", "plan", "quota_bytes", "used_bytes", "over_quota_bytes",
                 "usage_basis", "usage_as_of")
MONTHLY_COLUMNS = ("month", "tenant_id", "name", "plan", "days", "average_used_bytes", "peak_used_bytes",
                   "quota_bytes", "days_over_quota", "usage_basis")


def iso(epoch) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(epoch))) if epoch else ""


def daily_rows(tenants: list[dict], day: str) -> list[dict]:
    rows = []
    for tenant in sorted(tenants, key=lambda t: t["tenant_id"]):
        used = int(tenant.get("used_bytes") or 0)
        quota = tenant.get("quota_bytes")
        rows.append({"date": day, "tenant_id": tenant["tenant_id"], "name": tenant.get("name") or "",
                     "plan": tenant.get("plan") or "", "quota_bytes": "" if quota is None else int(quota),
                     "used_bytes": used, "over_quota_bytes": max(0, used - int(quota)) if quota is not None else 0,
                     "usage_basis": BASIS, "usage_as_of": iso(tenant.get("usage_reported_at"))})
    return rows


def to_csv(rows: list[dict], columns: tuple[str, ...]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({name: row.get(name, "") for name in columns})
    return out.getvalue()


def from_csv(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def monthly_rows(of: str, days: dict[str, list[dict]]) -> list[dict]:
    """Add up the daily rows of a month (day -> rows) per tenant; the last day names plan and quota."""
    per_tenant: dict[str, list[tuple[str, dict]]] = {}
    for day in sorted(days):
        for row in days[day]:
            per_tenant.setdefault(row["tenant_id"], []).append((day, row))
    rows = []
    for tenant_id in sorted(per_tenant):
        seen = per_tenant[tenant_id]
        used = [int(row["used_bytes"] or 0) for _, row in seen]
        last = seen[-1][1]
        rows.append({"month": of, "tenant_id": tenant_id, "name": last.get("name", ""), "plan": last.get("plan", ""),
                     "days": len(seen), "average_used_bytes": sum(used) // len(used), "peak_used_bytes": max(used),
                     "quota_bytes": last.get("quota_bytes", ""),
                     "days_over_quota": sum(1 for _, row in seen if int(row.get("over_quota_bytes") or 0) > 0),
                     "usage_basis": "/".join(sorted({row.get("usage_basis", "") for _, row in seen}))})
    return rows
