"""GET /accounts/{account_id}/statements (docs/api-portal.md): the days with a statement, newest first.

Read from s3://ll-statements as ll-statements writes it (services/statements/store.py):
`statements/<account>/<date>-<digest>.{json,csv}`, the digest of each object's own body, so a
rebuilt day has several objects of each kind; the newest of each is shown.
"""

from __future__ import annotations

import re

import portal_pages
from common import aws, settings

KIND = "statements"
_KEY = re.compile(r"^statements/(?P<account>[^/]+)/(?P<date>\d{4}-\d{2}-\d{2})-(?P<digest>[0-9a-f]{8})\.(?P<ext>json|csv)$")


def parse_key(key: str) -> dict | None:
    """The account, date, digest and extension a statement object's key names (None: not one)."""
    match = _KEY.match(key)
    return match.groupdict() if match else None


def objects(account_id: str, since: str | None = None) -> list[dict]:
    s3 = aws.client("s3")
    prefix = f"statements/{account_id}/"
    arguments = {"Bucket": settings.STATEMENTS_BUCKET, "Prefix": prefix}
    if since:
        arguments["StartAfter"] = f"{prefix}{since}"[:-1]       # keys of `since` sort after this
    out, token = [], None
    while True:
        if token:
            arguments["ContinuationToken"] = token
        page = s3.list_objects_v2(**arguments)
        out += page.get("Contents", [])
        token = page.get("NextContinuationToken")
        if not token:
            return out


def days(account_id: str, since: str | None = None, until: str | None = None) -> list[dict]:
    """One row per day with a statement, newest first. A rendering's JSON and CSV have digests of
    their own bodies, so each is chosen on its own: the newest object of its extension (the latest
    key when the times are equal, as `statements.find` does)."""
    found: dict[str, dict[str, list]] = {}
    for item in objects(account_id, since):
        parsed = parse_key(item["Key"])
        if parsed is None or parsed["account"] != account_id:
            continue
        if not portal_pages.in_window(parsed["date"], since, until):
            continue
        found.setdefault(parsed["date"], {}).setdefault(parsed["ext"], []).append(item)
    out = []
    for date, by_ext in found.items():
        row = {"date": date, "renderings": max(len(items) for items in by_ext.values()), "built_at": None}
        for ext in ("json", "csv"):
            items = sorted(by_ext.get(ext) or [], key=lambda item: (item.get("LastModified") is not None,
                                                                   item.get("LastModified") or 0, item["Key"]))
            row[f"{ext}_key"] = items[-1]["Key"] if items else None
            stamp = items[-1].get("LastModified") if items else None
            if ext == "json" and hasattr(stamp, "strftime"):
                row["built_at"] = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(row)
    return sorted(out, key=lambda row: row["date"], reverse=True)


def statements(event, account_id: str, merchant: dict) -> dict:
    size = portal_pages.limit(event)
    since, until = portal_pages.window(event)
    before = portal_pages.read_cursor(event, KIND, account_id)
    rows = days(account_id, since, until)
    if before is not None:
        rows = [row for row in rows if row["date"] < before]
    shown, cursor = portal_pages.page(rows, size, KIND, account_id, lambda row: row["date"])
    return {"account_id": account_id, "statements": shown, "next_cursor": cursor}
