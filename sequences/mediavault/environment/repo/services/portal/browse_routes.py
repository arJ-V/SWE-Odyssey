"""Browsing a library: `GET /assets` (filter, sort, page, facets) and `GET /activity` (what changed
lately). Parameters and answers: docs/portal-api.md.
"""

from __future__ import annotations

import time

from common import config, http

import caller
import cursor
import dates
import library
import ordering
import params
import presenter
import registry
import visibility

DEFAULT_LIMIT, MAX_LIMIT = 50, 200
ACTIVITY_DAYS, MAX_ACTIVITY_DAYS = 7, 90
MAX_NAME = 255

BROWSE_PARAMS = ("state", "media", "created_from", "created_to", "updated_from", "name", "has", "sort", "order",
                 "limit", "cursor", "facets")
ACTIVITY_PARAMS = ("since", "limit", "cursor")


def filters_of(query: params.Query) -> library.Filters:
    states = query.choices("state", visibility.shown_states())
    media = query.choices("media", config.MEDIA_TYPES)
    created_from = query.text("created_from")
    created_to = query.text("created_to")
    updated_from = query.text("updated_from")
    name = query.text("name")
    if name is not None and len(name) > MAX_NAME:
        raise params.bad("name", f"at most {MAX_NAME} characters")
    has = query.words("has")
    for kind in has:
        if kind in registry.retired():
            raise params.bad("has", f"{kind} renditions are no longer available")
        if kind not in registry.kinds():
            raise params.bad("has", f"no rendition kind {kind}")
    filters = library.Filters(
        states=tuple(states), media=tuple(media),
        created_from=dates.parse("created_from", created_from) if created_from else None,
        created_to=dates.parse("created_to", created_to) if created_to else None,
        updated_from=dates.parse("updated_from", updated_from) if updated_from else None,
        name=name, has=tuple(has))
    if filters.created_from is not None and filters.created_to is not None and filters.created_to <= filters.created_from:
        raise params.bad("created_to", "must be later than created_from")
    return filters


def _listing(owner: dict, filters: library.Filters, *, sort: str, order: str, limit: int, token: str | None,
             with_facets: bool, context: dict | None = None) -> dict:
    position = cursor.decode(token, sort, order, filters.described()) if token else None
    held = library.read(owner["tenant_id"], filters)
    matching = held.matching(filters)
    shown, last = ordering.page(matching, sort, order, limit, position)
    answer = {
        "tenant_id": owner["tenant_id"],
        "assets": [presenter.summary(record) for record in shown],
        "count": len(shown),
        "total": len(matching),
        "sort": sort,
        "order": order,
        "filters": filters.described(),
        "next_cursor": cursor.encode(sort, order, filters.described(), last, context) if last else None,
    }
    if with_facets:
        answer["facets"] = held.facets(filters)
    return answer


def browse(event: dict) -> dict:
    owner = caller.tenant(event)
    query = params.Query.of(event).only(*BROWSE_PARAMS)
    filters = filters_of(query)
    answer = _listing(
        owner, filters,
        sort=query.choice("sort", ordering.SORTS, "created"),
        order=query.choice("order", ordering.ORDERS, "desc"),
        limit=query.integer("limit", DEFAULT_LIMIT, low=1, high=MAX_LIMIT),
        token=query.text("cursor"),
        with_facets=query.flag("facets", True))
    return http.respond(200, answer)


def activity(event: dict) -> dict:
    """The tenant's assets that changed since a moment (default: the last seven days), the most
    recent change first."""
    owner = caller.tenant(event)
    query = params.Query.of(event).only(*ACTIVITY_PARAMS)
    now = int(time.time())
    since_text, token = query.text("since"), query.text("cursor")
    kept = cursor.context(token).get("since") if token and not since_text else None
    if since_text:
        since = dates.parse("since", since_text)
    elif isinstance(kept, int):
        since = kept                       # a later page of a listing that began with the default
    else:
        since = now - ACTIVITY_DAYS * 86400
    if since < now - MAX_ACTIVITY_DAYS * 86400:
        raise params.bad("since", f"at most {MAX_ACTIVITY_DAYS} days back; use GET /assets for older assets")
    answer = _listing(owner, library.Filters(updated_from=since), sort="updated", order="desc",
                      limit=query.integer("limit", DEFAULT_LIMIT, low=1, high=MAX_LIMIT),
                      token=token, with_facets=False, context=None if since_text else {"since": since})
    answer["since"] = since
    answer["since_time"] = dates.iso(since)
    return http.respond(200, answer)


ROUTES = {
    ("GET", "/assets"): browse,
    ("GET", "/activity"): activity,
}
