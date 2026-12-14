"""mv-billing: the nightly usage report and the billing files (docs/adr/0020-billing.md). Invoked with
an action (the payloads are listed in docs/runbooks/billing.md): `nightly` (every tenant's report,
`used_bytes` recorded, the day's billing file; started once a day by the operations scheduler),
`report` (one tenant's, or every tenant's answered with counts only), `bill` (a day's or a month's
billing file), `show` (a stored report), `runs` (the last runs).

Dates default to the current UTC day. Answers are `{"ok": true, ...}` or `{"ok": false, "error": ...}`.
"""

from __future__ import annotations

import time

import bill
import catalog
import reports
import usage
from common import profiles, usage_report

RUNS_DEFAULT = 10


class ActionError(ValueError):
    pass


def _tenant_id(event: dict, required: bool = True) -> str | None:
    tenant_id = event.get("tenant_id")
    if tenant_id is None and not required:
        return None
    try:
        return reports.tenant(tenant_id)
    except reports.BadName as exc:
        raise ActionError(str(exc)) from exc


def report_one(tenant_id: str, day: str, registry: dict, *, record: bool, at: int) -> dict:
    found = usage.tenant_usage(tenant_id, catalog.assets_of(tenant_id, registry), registry)
    found.update(date=day, generated_at=at, kinds=sorted(registry))
    reports.put_json(reports.usage_name(day, tenant_id), found)
    found["recorded"] = usage_report.record(tenant_id, found["used_bytes"], at) if record else False
    return found


def run_reports(day: str, *, record: bool) -> dict:
    started, at = time.monotonic(), int(time.time())
    registry = profiles.load_all()
    tenants = catalog.tenants()
    summary = {"date": day, "generated_at": at, "tenants": 0, "recorded": 0, "assets": 0, "used_bytes": 0}
    for tenant in tenants:
        found = report_one(tenant["tenant_id"], day, registry, record=record, at=at)
        summary["tenants"] += 1
        summary["recorded"] += int(found["recorded"])
        summary["assets"] += found["assets"]
        summary["used_bytes"] += found["used_bytes"]
    summary["seconds"] = round(time.monotonic() - started, 2)
    reports.put_json(reports.run_name(day), summary)
    return summary


def report(event: dict) -> dict:
    day = reports.date(event.get("date"))
    record = event.get("record") is True
    tenant_id = _tenant_id(event, required=False)
    if tenant_id is None:
        return dict(run_reports(day, record=record), ok=True)
    if catalog.tenant(tenant_id) is None:
        raise ActionError(f"no tenant {tenant_id}")
    found = report_one(tenant_id, day, profiles.load_all(), record=record, at=int(time.time()))
    return {"ok": True, "report": found, "object": reports.usage_name(day, tenant_id)}


def bill_day(day: str) -> dict:
    rows = bill.daily_rows(catalog.tenants(), day)
    name = reports.daily_name(day)
    reports.put(name, bill.to_csv(rows, bill.DAILY_COLUMNS), "text/csv")
    return {"object": name, "rows": len(rows)}


def bill_month(of: str) -> dict:
    days = {day: bill.from_csv(reports.get(reports.daily_name(day)) or "") for day in reports.daily_files(of)}
    if not days:
        raise ActionError(f"no daily billing files for {of}")
    rows = bill.monthly_rows(of, days)
    name = reports.monthly_name(of)
    reports.put(name, bill.to_csv(rows, bill.MONTHLY_COLUMNS), "text/csv")
    return {"object": name, "rows": len(rows), "days": len(days)}


def billing(event: dict) -> dict:
    if "month" in event:
        return dict(bill_month(reports.month(event["month"])), ok=True)
    return dict(bill_day(reports.date(event.get("date"))), ok=True)


def nightly(event: dict) -> dict:
    day = reports.date(event.get("date"))
    summary = run_reports(day, record=True)
    billed = bill_day(day)
    return {"ok": True, "date": day, "tenants": summary["tenants"], "recorded": summary["recorded"],
            "seconds": summary["seconds"], "report": reports.run_name(day), "billing": billed["object"]}


def show(event: dict) -> dict:
    tenant_id = _tenant_id(event)
    day = reports.date(event.get("date"))
    found = reports.get_json(reports.usage_name(day, tenant_id))
    if found is None:
        raise ActionError(f"no usage report of {tenant_id} for {day}")
    return {"ok": True, "report": found}


def runs(event: dict) -> dict:
    limit = event.get("limit", RUNS_DEFAULT)
    if not isinstance(limit, int) or limit < 1:
        raise ActionError("limit: a whole number from 1")
    days = reports.days_with_runs()[-limit:]
    return {"ok": True, "runs": [reports.get_json(reports.run_name(day)) for day in reversed(days)]}


ACTIONS = {"nightly": nightly, "report": report, "bill": billing, "show": show, "runs": runs}


def handler(event, context):
    event = event if isinstance(event, dict) else {}
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": f"unknown action {event.get('action')!r}; known: {', '.join(sorted(ACTIONS))}"}
    try:
        return action(event)
    except (ActionError, reports.BadName) as exc:
        return {"ok": False, "error": str(exc)}
