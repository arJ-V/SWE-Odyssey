"""How the portal shows an asset: one line of a listing, and the full view.

Both are built from the record as the catalog holds it and the kinds in profiles/, through
files.py for anything about files. Neither shows an object key, a bucket, a key alias or anything
else about where or how a file is stored: those are ours, and they change (a client that kept a key
would break when it does).

A listing line (`summary`) is what a grid needs: identity, state, the original's name, type and
size, when it arrived, and which renditions it has. The full view (`detail`) adds the client's
metadata, every file with its size and delivery route, the times the asset moved through the
pipeline, and, for a failed asset, why.
"""

from __future__ import annotations

import dates
import failures
import files

# Record attributes a listing line shows as they are (besides what files.py reads).
LISTED = ("asset_id", "state", "version", "original_name", "content_type", "media_type", "size_bytes",
          "duration_ms", "frame_width", "frame_height")
# Epoch attributes shown with their ISO text (dates.stamped).
TIMES = ("created_at", "updated_at")
DETAIL_TIMES = ("created_at", "probed_at", "rendered_at", "updated_at")

# A short word for each state that a person reads; clients branch on `state`.
STATUS = {
    "uploaded": "awaiting_upload",
    "probed": "processing",
    "rendering": "processing",
    "ready": "ready",
    "partial": "partially_ready",
    "failed": "failed",
}

# The steps of the timeline, in the order an asset passes them, with the record attribute that dates each.
TIMELINE = (("registered", "created_at"), ("inspected", "probed_at"), ("rendered", "rendered_at"))


def status(record: dict) -> str:
    state = record.get("state") or "uploaded"
    return STATUS.get(state, state)


def summary(record: dict) -> dict:
    """One line of a listing."""
    view = {name: record[name] for name in LISTED if record.get(name) is not None}
    view["status"] = status(record)
    dates.stamped(view, record, *TIMES)
    view["renditions"] = files.kinds_of(record)
    failure = failures.describe(record)
    if failure:
        view["failure"] = failure
    return view


def timeline(record: dict) -> list[dict]:
    steps = []
    for step, attribute in TIMELINE:
        if record.get(attribute) is not None:
            steps.append({"step": step, "at": record[attribute], "time": dates.iso(record[attribute])})
    return steps


def detail(record: dict, *, with_metadata: bool = True) -> dict:
    """The full view of one asset."""
    view = summary(record)
    dates.stamped(view, record, *DETAIL_TIMES)
    if record.get("declared_size") is not None:
        view["declared_size_bytes"] = record["declared_size"]
    if record.get("sha256"):
        view["sha256"] = record["sha256"]
    view["files"] = files.all_files(record)
    view["deliverable"] = files.deliverable(record)
    view["timeline"] = timeline(record)
    if with_metadata:
        view["metadata"] = dict(record.get("metadata") or {})
    else:
        view["metadata_keys"] = len(record.get("metadata") or {})
    return view
