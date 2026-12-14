"""One asset: `GET /assets/{id}` (the full view) and `GET /assets/{id}/status` (what a client polls
after an upload). Answers: docs/portal-api.md.
"""

from __future__ import annotations

from common import http

import caller
import failures
import files
import params
import presenter
import registry

# States in which the pipeline is still working on an asset.
PROCESSING = ("uploaded", "probed", "rendering")


def show(event: dict) -> dict:
    owner = caller.tenant(event)
    query = params.Query.of(event).only("metadata")
    with_metadata = query.flag("metadata", True)
    record = caller.asset(event, owner)
    return http.respond(200, presenter.detail(record, with_metadata=with_metadata))


def status(event: dict) -> dict:
    """Where an upload is. `pending` lists the kinds that apply to the asset's media type and are
    not stored yet, while the pipeline is working on it; once it is finished nothing is pending,
    whatever the asset has."""
    owner = caller.tenant(event)
    params.Query.of(event).only()
    record = caller.asset_files(event, owner)
    state = record.get("state") or "uploaded"
    stored = files.kinds_of(record)
    answer = {"asset_id": record["asset_id"], "state": state, "status": presenter.status(record),
              "version": record.get("version"), "finished": state not in PROCESSING,
              "deliverable": files.deliverable(record), "renditions": stored}
    if state in PROCESSING:
        answer["pending"] = [p["kind"] for p in registry.applicable(record.get("media_type")) if p["kind"] not in stored]
    failure = failures.describe(record)
    if failure:
        answer["failure"] = failure
    return http.respond(200, answer)


ROUTES = {
    ("GET", "/assets/{id}"): show,
    ("GET", "/assets/{id}/status"): status,
}
