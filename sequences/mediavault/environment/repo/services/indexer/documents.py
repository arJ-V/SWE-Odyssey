"""What the index keeps of an asset: its document, made from the catalog record as it is now.

A document holds what a search result shows and what search filters on, and nothing that can be
large: the record's metadata gives terms (terms.py) but is not copied. Its attributes:

| Attribute | From the record |
|---|---|
| `asset_id`, `name` | `asset_id`, `original_name` (cut to NAME_CHARS) |
| `media_type`, `content_type` | as recorded |
| `asset_state` | `state` (named apart so that nothing reads it as the asset's state of record) |
| `kinds` | the rendition kinds in service whose catalog field the record sets |
| `created_at`, `updated_at` | as recorded |
| `record_version` | `version`: which state change of the record the document was made from |
| `truncated` | whether the term caps left part of the record out (terms.py) |
| `indexed_at` | when the document was written |

`kinds` comes from the profiles in this function's package (`profiles.load_all()`), the same
registry the pipeline renders from: a kind added there is shown and filterable from its first
render with no change here, and a kind taken out of service stops being listed the next time each
record that had it changes. Nothing here names a kind.

Which assets are indexed at all is `indexable()`: every asset the portal shows, which is every
state but those in HIDDEN. An asset that moves into a hidden state leaves the index; one that
comes back out of it is indexed again, from its record, as if it were new.
"""

from __future__ import annotations

import time

import terms
from common import assets, profiles

HIDDEN = ("deleted",)
NAME_CHARS = 512
SHOWN = ("asset_id", "name", "media_type", "content_type", "asset_state", "kinds", "created_at", "updated_at")


def indexable(record: dict | None) -> bool:
    """Whether search shows this record. A record without a state is being created and is shown
    (as the portal shows it); one in a hidden state is not."""
    return record is not None and record.get("state") not in HIDDEN


def shown_states() -> tuple[str, ...]:
    return tuple(state for state in assets.STATES if state not in HIDDEN)


def kinds_of(record: dict, registry: dict[str, dict] | None = None) -> list[str]:
    """The kinds in service that the record has a file of, in kind order."""
    registry = profiles.load_all() if registry is None else registry
    return sorted(kind for kind, profile in registry.items()
                  if profile.get("catalog_field") and record.get(profile["catalog_field"]))


def build(record: dict, registry: dict[str, dict] | None = None) -> tuple[dict, dict[str, int]]:
    """(document, terms) for a record that indexable() accepts."""
    found, truncated = terms.of_record(record)
    doc = {
        "asset_id": record["asset_id"],
        "name": (record.get("original_name") or "")[:NAME_CHARS],
        "media_type": record.get("media_type") or "",
        "content_type": record.get("content_type") or "",
        "asset_state": record.get("state") or "uploaded",
        "kinds": kinds_of(record, registry),
        "created_at": int(record.get("created_at") or 0),
        "updated_at": int(record.get("updated_at") or record.get("created_at") or 0),
        "record_version": int(record.get("version") or 0),
        "truncated": truncated,
        "indexed_at": int(time.time()),
    }
    return doc, found


def same_terms(previous: dict | None, found: dict[str, int]) -> bool:
    return previous is not None and dict(previous.get("terms") or {}) == found


def shown_part(doc: dict) -> dict:
    """The attributes a search result shows."""
    return {name: doc[name] for name in SHOWN if name in doc}


def differs(previous: dict | None, doc: dict) -> bool:
    """Whether a document as built says anything the stored one does not (indexed_at aside)."""
    if previous is None:
        return True
    return any(previous.get(name) != value for name, value in doc.items() if name != "indexed_at")
