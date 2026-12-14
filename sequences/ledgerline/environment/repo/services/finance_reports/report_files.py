"""The report files: columns from contracts/report_columns.yaml, CSV and JSON, kept in ll-finance-exports.

    s3://ll-finance-exports/reports/<day>/<file>.json     the report as built (amounts in minor units)
    s3://ll-finance-exports/reports/<day>/<file>.csv      its rows for finance's spreadsheets
    s3://ll-finance-exports/reports/close/<period>/...    what a period close keeps (periods.py)

A report is written as a whole: the JSON first, then the CSV of each table it has. A report that
fails (a transaction type without a GL mapping, docs/runbooks/finance-trial-balance.md) writes no
file; the run's answer says why.
"""

from __future__ import annotations

import csv
import io
import json

from botocore.exceptions import ClientError

from common import accounts, aws, journal, registry, settings

PREFIX = "reports/"


class SpecError(RuntimeError):
    pass


def spec() -> dict:
    return registry.load_yaml("report_columns.yaml")


def withheld(name: str) -> bool:
    return any(name.startswith(prefix) for prefix in spec().get("withheld") or [])


def gl_names() -> dict[str, str]:
    return {str(item["gl"]): item["name"] for item in spec().get("gl_accounts") or []}


def columns(report: str, *, settled_types: list[str] | None = None) -> list[dict]:
    """The columns of a report, in order, with the per-role or per-type columns filled in."""
    definition = (spec().get("reports") or {}).get(report)
    if not definition:
        raise SpecError(f"contracts/report_columns.yaml has no report {report!r}")
    out = [dict(column) for column in definition.get("columns") or []]
    if definition.get("per_role"):
        out += [{"key": suffix, "heading": suffix, "amount": True} for suffix in role_suffixes()]
    if definition.get("per_type"):
        if settled_types is None:
            raise SpecError(f"report {report!r} needs the settled transaction types")
        out += [{"key": f"type:{name}", "heading": name, "amount": True} for name in settled_types]
    out += [dict(column) for column in definition.get("trailing") or []]
    refused = [column["key"] for column in out if withheld(str(column["key"]).split(":", 1)[-1])]
    if refused:
        raise SpecError(f"report {report!r} would print {', '.join(refused)}, which no report may print")
    return out


def role_suffixes() -> list[str]:
    """The ledger-account suffix of every account role, in the order the posting rules list them."""
    return list(accounts.roles().values())


def file_name(report: str) -> str:
    return spec()["reports"][report]["file"]


# --- rows ----------------------------------------------------------------------------------------

def cell(row: dict, column: dict) -> str:
    value = row.get(column["key"])
    if column.get("amount"):
        return journal.shown(value)
    if value is None:
        return ""
    return " ".join(str(item) for item in value) if isinstance(value, list) else str(value)


def to_csv(report: str, rows: list[dict], *, settled_types: list[str] | None = None) -> str:
    spec_columns = columns(report, settled_types=settled_types)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([column["heading"] for column in spec_columns])
    for row in rows:
        writer.writerow([cell(row, column) for column in spec_columns])
    return buffer.getvalue()


def table(report: str, rows: list[dict], *, settled_types: list[str] | None = None) -> list[list[str]]:
    """Heading and rows as text, for ledgerctl."""
    spec_columns = columns(report, settled_types=settled_types)
    return [[column["heading"] for column in spec_columns]] + [[cell(row, column) for column in spec_columns]
                                                                for row in rows]


def clean(value):
    """A report's JSON without anything a report may not print, at any depth."""
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items() if not withheld(str(key))}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


# --- objects -------------------------------------------------------------------------------------

def key(folder: str, report: str, extension: str) -> str:
    """The object of a table (CSV, named by contracts/report_columns.yaml) or of a whole report
    (JSON, named after the report: trial-balance.json, gl-compare.json, ...)."""
    name = file_name(report) if extension == "csv" else report.replace("_", "-")
    return f"{PREFIX}{folder}/{name}.{extension}"


def store(folder: str, name: str, document: dict, tables: dict[str, tuple[list[dict], list[str] | None]]) -> list[str]:
    """Write one report: `name`.json (the whole document) and one CSV per table; the keys written."""
    s3 = aws.client("s3")
    written = []
    body = json.dumps(clean(document), indent=1, sort_keys=True, default=str).encode()
    json_key = key(folder, name, "json")
    s3.put_object(Bucket=settings.FINANCE_EXPORTS_BUCKET, Key=json_key, Body=body, ContentType="application/json")
    written.append(json_key)
    for report, (rows, settled_types) in tables.items():
        csv_key = key(folder, report, "csv")
        s3.put_object(Bucket=settings.FINANCE_EXPORTS_BUCKET, Key=csv_key,
                      Body=to_csv(report, rows, settled_types=settled_types).encode(), ContentType="text/csv")
        written.append(csv_key)
    return written


def load(folder: str, name: str) -> dict | None:
    """A stored report's JSON, or None when it was never written."""
    try:
        body = aws.client("s3").get_object(Bucket=settings.FINANCE_EXPORTS_BUCKET, Key=key(folder, name, "json"))["Body"]
    except ClientError as exc:
        if aws.error_code(exc) in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    return json.loads(body.read())


def listing(folder: str) -> list[str]:
    """The objects kept under reports/<folder>/."""
    s3 = aws.client("s3")
    out, token = [], None
    while True:
        arguments = {"Bucket": settings.FINANCE_EXPORTS_BUCKET, "Prefix": f"{PREFIX}{folder}/"}
        if token:
            arguments["ContinuationToken"] = token
        page = s3.list_objects_v2(**arguments)
        out += [item["Key"] for item in page.get("Contents", [])]
        token = page.get("NextContinuationToken")
        if not token:
            return sorted(out)
