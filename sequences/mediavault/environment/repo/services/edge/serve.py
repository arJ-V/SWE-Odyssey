"""Answering `GET /assets/{id}/renditions/{kind}` at the edge.

1. A stored entry that is still fresh is served from the store (`X-Cache: Hit`), its links'
   `expires_in` reduced by the entry's age (policy.aged).
2. Otherwise the delivery function is asked (origin.py). Its answer goes to the client as it
   came (`X-Cache: Miss`), and is stored if policy.keep_seconds says so and no purge over it
   happened while it was being fetched (common/edge_cache.fill). Before asking, the edge marks
   the asset as being filled (common/edge_cache.mark_fill), so that a purge on change knows to
   fence it; if the mark cannot be written, the answer is served and not kept.
3. A request the edge does not keep anything for (an asset id or kind that could not be a
   stored entry's) is passed to the origin and never stored (`X-Cache: Pass`).

If the store cannot be read or written, the edge still answers from the origin: the cache may
make answers faster, never make them fail. If the origin cannot be asked, the answer is `502`
`origin_unavailable`; a stale entry is not served in its place, because a stale answer may
name a file its owner has since removed.
"""

from __future__ import annotations

import re
import traceback

import origin
import policy
from common import edge_cache, http

ASSET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
KIND = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def cacheable(asset_id: str, kind: str) -> bool:
    return bool(ASSET_ID.match(asset_id) and KIND.match(kind))


def _headers(cache: str, age: int | None = None, keep: int | None = None) -> dict:
    headers = {"X-Cache": cache, "Cache-Control": "private, no-store"}
    if age is not None:
        headers["Age"] = str(age)
    if keep:
        headers["Cache-Control"] = f"private, max-age={keep}"
    return headers


def _respond(status: int, answer: dict, headers: dict) -> dict:
    response = http.respond(status, answer)
    response["headers"].update(headers)
    return response


def _stored(tenant_id: str, asset_id: str, kind: str, now: int) -> dict | None:
    try:
        entry = edge_cache.get(tenant_id, asset_id, kind)
    except Exception:  # noqa: BLE001 - a store that cannot be read is a miss
        traceback.print_exc()
        return None
    if entry is None or int(entry.get("fresh_until_ms") or 0) <= now:
        return None
    return entry


def answer(event: dict, request_id: str | None = None) -> dict:
    tenant_id = http.tenant_id(event)
    asset_id = http.path_parameter(event, "id")
    kind = http.path_parameter(event, "kind")
    keep_any = cacheable(asset_id, kind)
    now = edge_cache.now_ms()
    if keep_any:
        entry = _stored(tenant_id, asset_id, kind, now)
        if entry is not None:
            age = max(0, (now - int(entry["stored_ms"])) // 1000)
            status = int(entry["status"])
            left = max(0, (int(entry["fresh_until_ms"]) - now) // 1000)
            return _respond(status, policy.aged(status, entry["answer"], age), _headers("Hit", age, left))
    started = edge_cache.now_ms()
    marked = False
    if keep_any:
        try:
            edge_cache.mark_fill(tenant_id, asset_id, started)
            marked = True
        except Exception:  # noqa: BLE001 - without the mark the answer is served, not kept
            traceback.print_exc()
    try:
        status, body, _, took = origin.ask(tenant_id, asset_id, kind, request_id)
    except origin.OriginError as exc:
        print(f"[edge] origin: {exc}")
        raise http.ApiError(502, "origin_unavailable", "the delivery service did not answer; try again") from exc
    if not keep_any:
        return _respond(status, body, _headers("Pass"))
    keep = policy.keep_seconds(status, body) if marked else 0
    if keep:
        try:
            if not edge_cache.fill(tenant_id, asset_id, kind, status=status, answer=body, started_ms=started,
                                   fresh_ms=keep * 1000, origin_ms=took):
                keep = 0
        except Exception:  # noqa: BLE001 - not kept; the client still gets its answer
            traceback.print_exc()
            keep = 0
    return _respond(status, body, _headers("Miss", 0, keep))
