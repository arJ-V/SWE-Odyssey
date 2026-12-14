"""Which event, if any, a change to an asset announces.

The stream says only *that* an asset changed (KEYS_ONLY; common/asset_changes.py). What changed is
worked out from two things:

- **The record as it is now**, and whether its state changed during the changes being handled.
  `transition()` (common/assets.py) stamps `updated_at` on every change of state and on nothing else
  the pipeline writes, so a record whose `updated_at` is not older than the first of the asset's
  changes in the batch (less `SKEW_SEC`, for clocks that count whole seconds) changed state during
  them: it is *fresh*. A record that changed for any other reason (a rendition's key recorded, a
  release step tidying attributes, a counter) is not fresh, and announces nothing, whatever its
  state. That is what keeps a library-wide repair from announcing every asset it touches.
- **What was announced for the asset before**, the `asset#` entries of the webhooks table
  (common/webhook_store.py), oldest first.

The rules, for a fresh record:

| State now | Announced before | Event |
|---|---|---|
| `ready`, `partial`, `failed` | last was `asset.deleted` | `asset.restored` |
| `ready`, `partial` | never `asset.ready` | `asset.ready` |
| `failed` | anything else | `asset.failed` |
| `deleted` | last was not `asset.deleted` | `asset.deleted` |

A record that is gone (the stream's REMOVE) announces `asset.deleted` unless the last announcement
was already that. Everything else announces nothing. Each announcement is stored under the record's
`version`, conditionally, so a change delivered twice, or a batch retried, announces once.
"""

from __future__ import annotations

import events

SKEW_SEC = 2


def fresh(record: dict | None, first_change_at: float | None) -> bool:
    """Whether the record's state changed during the changes seen (from `first_change_at`, epoch
    seconds, the stream's time of the asset's first change in the batch)."""
    if record is None or first_change_at is None:
        return False
    return int(record.get("updated_at") or 0) >= int(first_change_at) - SKEW_SEC


def announcement(record: dict | None, history: list[dict], is_fresh: bool) -> str | None:
    """The event type to announce, or None. `history` is what was announced for the asset, oldest
    first; `record` None means the record is gone."""
    last = history[-1]["type"] if history else None
    if record is None:
        return None if last == events.DELETED else events.DELETED
    if not is_fresh:
        return None
    state = record.get("state")
    if state in (*events.USABLE, events.REFUSED) and last == events.DELETED:
        return events.RESTORED
    if state in events.USABLE:
        if not any(entry["type"] == events.READY for entry in history):
            return events.READY
        return None
    if state == events.REFUSED:
        return events.FAILED
    if state == events.GONE:
        return None if last == events.DELETED else events.DELETED
    return None
