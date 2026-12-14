"""Several assets at once: `POST /assets/lookup`. Answers: docs/portal-api.md.

A grid that keeps a selection, or a page that shows a customer's own list of assets (a playlist in
their CMS, say), needs a summary of each without a request per asset and without reading the whole
library. The body names up to `MAX_IDS` asset ids; the answer has a summary for each one the portal
shows, in the order asked, and lists the others under `not_found`, without saying why: an id that
does not exist, another tenant's and a deleted one look the same (caller.py, visibility.py).

It is a POST because a list of ids does not fit a query string, not because it changes anything:
nothing is written.
"""

from __future__ import annotations

from common import http

import caller
import library
import params
import presenter
import visibility

MAX_IDS = 100


def lookup(event: dict) -> dict:
    owner = caller.tenant(event)
    params.Query.of(event).only()
    body = http.json_body(event)
    unknown = sorted(set(body) - {"asset_ids"})
    if unknown:
        raise http.ApiError(400, "bad_request", f"{unknown[0]}: not a field of this request (it takes: asset_ids)")
    wanted = body.get("asset_ids")
    if not isinstance(wanted, list) or not wanted or not all(isinstance(i, str) and i for i in wanted):
        raise http.ApiError(400, "bad_request", "asset_ids: a list of asset ids")
    wanted = list(dict.fromkeys(wanted))
    if len(wanted) > MAX_IDS:
        raise http.ApiError(400, "bad_request", f"asset_ids: at most {MAX_IDS} ids per request")
    plausible = [i for i in wanted if len(i) <= caller.MAX_ASSET_ID and i.isprintable() and "/" not in i]
    records = library.many(owner["tenant_id"], plausible)
    shown = [records[i] for i in wanted if visibility.shown(records.get(i))]
    missing = [i for i in wanted if not visibility.shown(records.get(i))]
    return http.respond(200, {"tenant_id": owner["tenant_id"], "assets": [presenter.summary(r) for r in shown],
                              "not_found": missing})


ROUTES = {
    ("POST", "/assets/lookup"): lookup,
}
