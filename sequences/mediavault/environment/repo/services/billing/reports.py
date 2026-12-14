"""Where the usage reports and billing files are, in the reports bucket (layout: docs/runbooks/billing.md).

Dates are UTC days (`2026-11-30`), months `2026-11`. The bucket is versioned, so a day run again keeps
the earlier run's files as older versions. Reports are ours, about tenants, not objects stored for
them: they take the bucket's default key (the content key). This module is the one place these names
are made and read.
"""

from __future__ import annotations

import json
import re
import time

from common import aws

BUCKET = "mv-reports"
USAGE = "usage"
BILLING = "billing"
DAILY = "daily"
MONTHLY = "monthly"
RUN = "_run.json"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH = re.compile(r"^\d{4}-\d{2}$")
_TENANT = re.compile(r"^t-[a-z0-9-]{1,60}$")


class BadName(ValueError):
    """A date, month or tenant id that cannot name a report."""


def today(at: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() if at is None else at))


def date(value: str | None, at: float | None = None) -> str:
    if value is None:
        return today(at)
    if not isinstance(value, str) or not _DATE.match(value):
        raise BadName(f"not a date (YYYY-MM-DD): {value!r}")
    try:
        time.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise BadName(f"not a date: {value!r}") from exc
    return value


def month(value: str) -> str:
    if not isinstance(value, str) or not _MONTH.match(value) or not 1 <= int(value[5:]) <= 12:
        raise BadName(f"not a month (YYYY-MM): {value!r}")
    return value


def tenant(value: str) -> str:
    if not isinstance(value, str) or not _TENANT.match(value):
        raise BadName(f"not a tenant id: {value!r}")
    return value


def usage_name(day: str, tenant_id: str) -> str:
    return "/".join((USAGE, date(day), tenant(tenant_id) + ".json"))


def run_name(day: str) -> str:
    return "/".join((USAGE, date(day), RUN))


def daily_name(day: str) -> str:
    return "/".join((BILLING, DAILY, date(day) + ".csv"))


def monthly_name(of: str) -> str:
    return "/".join((BILLING, MONTHLY, month(of) + ".csv"))


def put(name: str, text: str, content_type: str) -> None:
    aws.s3().put_object(Bucket=BUCKET, Key=name, Body=text.encode(), ContentType=content_type)


def put_json(name: str, document: dict) -> None:
    put(name, json.dumps(document, indent=1, sort_keys=True) + "\n", "application/json")


def get(name: str) -> str | None:
    try:
        return aws.s3().get_object(Bucket=BUCKET, Key=name)["Body"].read().decode()
    except aws.s3().exceptions.NoSuchKey:
        return None


def get_json(name: str) -> dict | None:
    text = get(name)
    return json.loads(text) if text is not None else None


def names(prefix: str) -> list[str]:
    """The names under a prefix, sorted."""
    found: list[str] = []
    args = dict(Bucket=BUCKET, Prefix=prefix)
    while True:
        page = aws.s3().list_objects_v2(**args)
        found += [o["Key"] for o in page.get("Contents", [])]
        if not page.get("IsTruncated"):
            return sorted(found)
        args["ContinuationToken"] = page["NextContinuationToken"]


def days_with_runs() -> list[str]:
    """The days a run left its summary, oldest first."""
    found = []
    for name in names(USAGE + "/"):
        parts = name.split("/")
        if len(parts) == 3 and parts[2] == RUN:
            found.append(parts[1])
    return found


def daily_files(of: str) -> list[str]:
    """The days of a month that have a daily billing file, oldest first."""
    prefix = "/".join((BILLING, DAILY, month(of) + "-"))
    return [n.rsplit("/", 1)[-1][:-len(".csv")] for n in names(prefix) if n.endswith(".csv")]
