"""What an export holds: which assets, which of their attributes, which files.

- **Assets.** Every asset of the tenant that the customer can see in the portal, in whatever state:
  a failed upload is part of the customer's library and is exported as a record, with the files it
  has. An asset in a HIDDEN state is left out, record and files, as the portal leaves it out
  (services/portal/visibility.py holds the same rule). The decision is taken on the record as read
  when its page is copied, not when the export was planned: an asset deleted while the export runs
  is not exported.
- **Attributes.** What the APIs show of an asset (`common/views.py`, PUBLIC), plus what the customer
  gave or can check: its metadata, the SHA-256 of the original, the frame size and when it last
  changed. Nothing else of the record: no object keys, no bookkeeping of the pipeline.
- **Files.** The original, then one file per rendition kind declared in `profiles/` whose catalog
  field the record sets, in kind order: the same reading of a record as the portal's and the
  delivery API's (docs/adr/0001-rendition-profiles.md). A kind added to `profiles/` is exported
  from the next deploy on; a kind removed from it is not. This module names no kind.
"""

from __future__ import annotations

from typing import NamedTuple

from common import assets, keys, profiles, views

HIDDEN = ("deleted",)
assert set(HIDDEN) <= set(assets.STATES), "HIDDEN names a state common/assets.py does not declare"

EXTRA = ("metadata", "sha256", "frame_width", "frame_height", "updated_at")


class File(NamedTuple):
    kind: str
    key: str              # as the record names it; the export's path is made from it (layout.file_path)
    content_type: str | None


def shown(record: dict | None) -> bool:
    return record is not None and record.get("state") not in HIDDEN


def exported(record: dict) -> dict:
    """The record as the export carries it."""
    return {name: record[name] for name in views.PUBLIC + EXTRA if record.get(name) is not None}


def files(record: dict) -> list[File]:
    found = []
    if record.get("original_key"):
        found.append(File(keys.ORIGINAL, record["original_key"], record.get("content_type")))
    for kind, profile in sorted(profiles.load_all().items()):
        key = record.get(profile["catalog_field"])
        if key:
            found.append(File(kind, key, profile["content_type"]))
    return found
