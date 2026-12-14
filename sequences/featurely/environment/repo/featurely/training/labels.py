"""Label files: CSV with a header, one row per label. `customer_id` and `label_time` are required;
every other column (the label itself, e.g. churned_30d) is carried into the training set as is.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
from pathlib import Path

from featurely.errors import UsageError

REQUIRED = ("customer_id", "label_time")


@dataclasses.dataclass
class Labels:
    columns: list[str]                 # the file's header
    rows: list[dict[str, str]]
    times: list[dt.datetime]           # label_time of each row, naive


def parse_time(text: str) -> dt.datetime:
    # Label times are UTC.
    return dt.datetime.fromisoformat(text.strip()).replace(tzinfo=None)


def read(path: str | Path) -> Labels:
    path = Path(path)
    if not path.is_file():
        raise UsageError(f"no label file {path}")
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        missing = [c for c in REQUIRED if c not in columns]
        if missing:
            raise UsageError(f"{path}: missing column(s) {', '.join(missing)}")
        rows = list(reader)
    try:
        times = [parse_time(row["label_time"]) for row in rows]
    except ValueError as exc:
        raise UsageError(f"{path}: label_time: {exc}") from None
    return Labels(columns=columns, rows=rows, times=times)
