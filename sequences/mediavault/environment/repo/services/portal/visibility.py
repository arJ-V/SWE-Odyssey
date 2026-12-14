"""Which of a tenant's assets the portal shows.

An asset that its owner removed is in state `deleted` (docs/adr/0003-asset-states.md). The portal
does not show it: it is left out of every listing, every count and every facet, and a request that
names it answers `404 not_found`, exactly as for an id that never existed, so that a client cannot
tell a removed asset from a mistyped one. An asset that comes back out of `deleted` is shown again
from that moment, because the portal decides on the record's `state` as it reads it and keeps no
list of its own.

Every other state is shown, including `failed`: a customer who uploaded something that could not
be used needs to see that, and why.

The states come from common/assets.py, not from a list here, so a state added there is shown by
default; one that must be hidden is added to HIDDEN.
"""

from __future__ import annotations

from common import assets, http

HIDDEN = ("deleted",)


def shown_states() -> tuple[str, ...]:
    return tuple(state for state in assets.STATES if state not in HIDDEN)


def shown(record: dict | None) -> bool:
    """Whether the portal shows this record. A record without a state is shown: it is being
    created, and hiding it would make an upload vanish until its first state is written."""
    return record is not None and record.get("state") not in HIDDEN


def require(record: dict | None) -> dict:
    """The record, when the portal shows it; `404 not_found` otherwise."""
    if not shown(record):
        raise http.ApiError(404, "not_found", "no such asset")
    return record
