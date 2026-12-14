"""Answering a search: `GET /search` on the PortalAPI (a route the indexer's component adds to it).

    GET /search?q=<text>[&media=video][&state=ready][&has=<kind>][&sort=relevance|newest]
               [&prefix=true|false][&limit=25][&cursor=...]

The query is cut into terms exactly as records are (terms.py). An asset matches when it has every
term; the last term also matches as the start of a longer one while `prefix` is true (the
default), so a search box can ask as the user types. Search reads the tenant's documents (at most
MAX_DOCUMENTS; common/search_index.py says why there are no postings), applies the filters, and
scores what is left.

Ranking (`sort=relevance`): the sum over the query's terms of the weight of the best source each
matched in (a match in the file name counts for more than one in metadata; terms.SOURCES), then
newest first, then asset id. `sort=newest` orders by creation time alone.

Answer:

    {"query": "...", "terms": [...], "results": [{"asset_id", "name", "media_type", "content_type",
     "state", "kinds", "created_at", "updated_at", "score"}, ...],
     "total": <matches>, "complete": true, "next": "<cursor>" | null}

`complete` is false when the tenant has more documents than one search reads: the results are
then right but may not be all there are, and `total` counts what was read. A cursor continues the same query with
the same filters; it is refused with any other.
"""

from __future__ import annotations

import base64
import hashlib
import json

import documents
import terms
from common import http, profiles, search_index

# Documents one search reads at most; a tenant with more gets `complete: false`.
MAX_DOCUMENTS = search_index.MAX_DOCUMENTS
DEFAULT_LIMIT = 25
MAX_LIMIT = 100
MAX_QUERY = 200
SORTS = ("relevance", "newest")


def _parameter(event: dict, name: str) -> str | None:
    value = (event.get("queryStringParameters") or {}).get(name)
    return value if value not in (None, "") else None


def _flag(event: dict, name: str, default: bool) -> bool:
    value = _parameter(event, name)
    if value is None:
        return default
    if value.lower() in ("true", "1", "yes"):
        return True
    if value.lower() in ("false", "0", "no"):
        return False
    raise http.ApiError(400, "bad_query", f"{name} is true or false")


def request_of(event: dict) -> dict:
    """The search request's parameters, checked."""
    text = _parameter(event, "q")
    if text is None:
        raise http.ApiError(400, "bad_query", "q is required")
    if len(text) > MAX_QUERY:
        raise http.ApiError(400, "bad_query", f"q is at most {MAX_QUERY} characters")
    wanted = terms.of_query(text)
    if not wanted:
        raise http.ApiError(400, "bad_query", "q has no words to search for")
    media = _parameter(event, "media")
    state = _parameter(event, "state")
    if state is not None and state not in documents.shown_states():
        raise http.ApiError(400, "bad_query", f"state is one of {', '.join(documents.shown_states())}")
    kind = _parameter(event, "has")
    if kind is not None and kind not in profiles.load_all():
        raise http.ApiError(400, "unknown_kind", f"no rendition kind {kind} is in service")
    sort = _parameter(event, "sort") or "relevance"
    if sort not in SORTS:
        raise http.ApiError(400, "bad_query", f"sort is one of {', '.join(SORTS)}")
    try:
        limit = int(_parameter(event, "limit") or DEFAULT_LIMIT)
    except ValueError as exc:
        raise http.ApiError(400, "bad_query", "limit is a whole number") from exc
    if not 1 <= limit <= MAX_LIMIT:
        raise http.ApiError(400, "bad_query", f"limit is between 1 and {MAX_LIMIT}")
    return {"q": text, "terms": wanted, "media": media, "state": state, "has": kind, "sort": sort,
            "prefix": _flag(event, "prefix", True), "limit": limit}


# --- cursors ------------------------------------------------------------------------------------

def _fingerprint(request: dict) -> str:
    shape = {k: request[k] for k in ("terms", "media", "state", "has", "sort", "prefix")}
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]


def encode_cursor(request: dict, offset: int) -> str:
    raw = json.dumps({"f": _fingerprint(request), "o": offset}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(request: dict, cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        offset = int(data["o"])
        fingerprint = data["f"]
    except (ValueError, KeyError, TypeError) as exc:
        raise http.ApiError(400, "bad_cursor", "the cursor is not one this route gave") from exc
    if fingerprint != _fingerprint(request) or offset < 0:
        raise http.ApiError(400, "bad_cursor", "the cursor belongs to another query")
    return offset


# --- matching -----------------------------------------------------------------------------------

READ = ("asset_id", "name", "media_type", "content_type", "asset_state", "kinds", "created_at", "updated_at", "terms")


def score(doc: dict, request: dict) -> int:
    """The document's score for the query, or 0 when it does not have every term. Each query term
    counts the weight of the best source it matched in; the last term, while `prefix`, also
    matches the start of a longer term."""
    held = doc.get("terms") or {}
    last = len(request["terms"]) - 1
    total = 0
    for position, term in enumerate(request["terms"]):
        weight = held.get(term, 0)
        if request["prefix"] and position == last:
            weight = max([weight] + [w for t, w in held.items() if t.startswith(term)])
        if not weight:
            return 0
        total += int(weight)
    return total


def _filtered(doc: dict, request: dict) -> bool:
    if doc.get("asset_state") not in documents.shown_states():
        return False
    if request["media"] and doc.get("media_type") != request["media"]:
        return False
    if request["state"] and doc.get("asset_state") != request["state"]:
        return False
    if request["has"] and request["has"] not in (doc.get("kinds") or []):
        return False
    return True


def result(doc: dict, points: int) -> dict:
    shown = documents.shown_part(doc)
    shown["state"] = shown.pop("asset_state", None)
    shown["score"] = points
    return shown


def search(tenant_id: str, request: dict, offset: int = 0) -> dict:
    hits, read = [], 0
    for doc in search_index.iter_documents(tenant_id, attributes=READ, most=MAX_DOCUMENTS):
        read += 1
        if not _filtered(doc, request):
            continue
        points = score(doc, request)
        if points:
            hits.append((points, doc))
    complete = read < MAX_DOCUMENTS or search_index.count(tenant_id) <= MAX_DOCUMENTS
    if request["sort"] == "newest":
        hits.sort(key=lambda hit: (-int(hit[1].get("created_at") or 0), hit[1]["asset_id"]))
    else:
        hits.sort(key=lambda hit: (-hit[0], -int(hit[1].get("created_at") or 0), hit[1]["asset_id"]))
    page = hits[offset:offset + request["limit"]]
    more = offset + request["limit"] < len(hits)
    return {"query": request["q"], "terms": request["terms"], "results": [result(doc, points) for points, doc in page],
            "total": len(hits), "complete": complete,
            "next": encode_cursor(request, offset + request["limit"]) if more else None}


def answer(event: dict) -> dict:
    tenant_id = http.tenant_id(event)
    request = request_of(event)
    offset = decode_cursor(request, _parameter(event, "cursor"))
    return http.respond(200, search(tenant_id, request, offset))
