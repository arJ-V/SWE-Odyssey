"""An asset's files, as the portal lists them: from the asset's record and the kinds in profiles/.

This module is the one place the portal decides what files an asset has. Every answer that shows
files (the asset view, the renditions routes, the `renditions` of a listing, the `has` filter)
asks it, so that they cannot disagree.

- The original is listed when the record names one (`original_key`).
- A rendition is listed for every kind in service (registry.py) whose `catalog_field` the record
  sets. Its size is the record's `rendition_sizes` entry for the kind, when there is one.

The record is the only thing that knows where an asset's files are (docs/adr/0002-key-grammar.md):
nothing here builds a key, lists a bucket or asks storage whether an object exists. Keys are not
shown to clients either; a client fetches a file through the delivery API, whose route each entry
names (`delivery`).

A listing reads records through a projection (library.py) that holds `ATTRIBUTES` and the catalog
fields of the kinds in service; anything this module reads from a record must be in it.
"""

from __future__ import annotations

from common import keys

import registry

# Record attributes read here besides the kinds' catalog fields.
ATTRIBUTES = ("asset_id", "original_key", "original_name", "content_type", "size_bytes", "rendition_sizes")

# States in which the delivery API hands out links (services/deliver/handler.py).
DELIVERABLE = ("ready", "partial")

ORIGINAL = keys.ORIGINAL


def delivery_path(asset_id: str, kind: str) -> str:
    """The DeliveryAPI route that serves one file of an asset (docs/api.md)."""
    return f"/assets/{asset_id}/renditions/{kind}"


def _entry(record: dict, kind: str, role: str, content_type, size, filename) -> dict:
    entry = {"kind": kind, "role": role, "content_type": content_type,
             "delivery": {"api": "DeliveryAPI", "path": delivery_path(record["asset_id"], kind)}}
    if size is not None:
        entry["size_bytes"] = size
    if filename:
        entry["filename"] = filename
    return entry


def original(record: dict) -> dict | None:
    if not record.get("original_key"):
        return None
    return _entry(record, ORIGINAL, "original", record.get("content_type"), record.get("size_bytes"),
                  record.get("original_name"))


def renditions(record: dict) -> list[dict]:
    """The asset's renditions, one entry per kind in service that the record names, in kind order."""
    sizes = record.get("rendition_sizes") or {}
    found = []
    for kind, profile in sorted(registry.kinds().items()):
        if not record.get(profile["catalog_field"]):
            continue
        found.append(_entry(record, kind, "rendition", profile.get("content_type"), sizes.get(kind),
                            profile.get("filename")))
    return found


def rendition(record: dict, kind: str) -> dict | None:
    """The entry for one kind, or None when the asset has no rendition of it."""
    for entry in renditions(record):
        if entry["kind"] == kind:
            return entry
    return None


def kinds_of(record: dict) -> list[str]:
    """The kinds of the asset's renditions, sorted (the `renditions` of a summary)."""
    return [entry["kind"] for entry in renditions(record)]


def all_files(record: dict) -> list[dict]:
    """The original first, then the renditions."""
    first = original(record)
    return ([first] if first else []) + renditions(record)


def deliverable(record: dict) -> bool:
    return record.get("state") in DELIVERABLE
