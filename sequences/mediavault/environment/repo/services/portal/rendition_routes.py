"""An asset's files: `GET /assets/{id}/renditions` and `GET /assets/{id}/renditions/{kind}`.

The portal describes files; it does not hand out links. Each entry names the delivery API route
that does (`delivery`), which a client calls with the same `X-Tenant-Id` for a time-limited link
(docs/api.md). The two APIs answer alike about kinds: a retired kind is `410 gone` in both, a name
no profile has is `404 unknown_kind`, a kind the asset has no file of is `404 rendition_not_found`.

`kind` may also be `original`, as in the delivery API.
"""

from __future__ import annotations

from common import http

import caller
import files
import params
import registry


def listing(event: dict) -> dict:
    owner = caller.tenant(event)
    params.Query.of(event).only()
    record = caller.asset_files(event, owner)
    return http.respond(200, {"asset_id": record["asset_id"], "state": record.get("state"),
                              "deliverable": files.deliverable(record), "files": files.all_files(record)})


def one(event: dict) -> dict:
    owner = caller.tenant(event)
    params.Query.of(event).only()
    kind = http.path_parameter(event, "kind")
    record = caller.asset_files(event, owner)
    if kind == files.ORIGINAL:
        entry = files.original(record)
        if entry is None:
            raise http.ApiError(404, "rendition_not_found", "the asset has no original")
    else:
        registry.resolve(kind)
        entry = files.rendition(record, kind)
        if entry is None:
            raise http.ApiError(404, "rendition_not_found", f"the asset has no {kind}")
    return http.respond(200, dict(entry, asset_id=record["asset_id"], state=record.get("state"),
                                  deliverable=files.deliverable(record)))


ROUTES = {
    ("GET", "/assets/{id}/renditions"): listing,
    ("GET", "/assets/{id}/renditions/{kind}"): one,
}
