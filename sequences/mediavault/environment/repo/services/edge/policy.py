"""What the edge keeps, and for how long.

| Origin answer | Kept for | Why |
|---|---|---|
| `200` | `min(TTL_SEC, expires_in - LINK_MARGIN_SEC)` | links in the answer must still work when it is served from here; a client that gets an answer late in its life gets the remaining validity as `expires_in`, never more |
| `404` `not_found`, `unknown_kind`, `rendition_not_found`; `410` | NEGATIVE_TTL_SEC | absent things are asked for again and again (players probing for a kind); a change to the asset purges the entry anyway |
| `409` `not_ready` | not kept | the asset is being processed and will change soon |
| anything else (`4xx` about the request, `5xx`) | not kept | errors about this request, or the origin's trouble, are not an answer about the file |

An answer that would be kept for less than MIN_KEEP_SEC is not kept at all.

A `200` answer may hold links in other fields than `url` (a rendition of several files lists
them); every link in an answer was signed at the same moment with the same lifetime, so
`expires_in` covers them all.
"""

from __future__ import annotations

TTL_SEC = 120
NEGATIVE_TTL_SEC = 30
LINK_MARGIN_SEC = 60
MIN_KEEP_SEC = 5
NEGATIVE = {404: ("not_found", "unknown_kind", "rendition_not_found"), 410: None}


def keep_seconds(status: int, answer: dict) -> int:
    """How long the edge may serve this answer from its store; 0 means not at all."""
    if status == 200:
        try:
            lifetime = int(answer.get("expires_in"))
        except (TypeError, ValueError):
            return 0
        seconds = min(TTL_SEC, lifetime - LINK_MARGIN_SEC)
    elif status in NEGATIVE and (NEGATIVE[status] is None or answer.get("error") in NEGATIVE[status]):
        seconds = NEGATIVE_TTL_SEC
    else:
        return 0
    return seconds if seconds >= MIN_KEEP_SEC else 0


def aged(status: int, answer: dict, age_sec: int) -> dict:
    """The answer as served `age_sec` after the origin gave it: a link's remaining validity."""
    if status != 200 or "expires_in" not in answer:
        return dict(answer)
    try:
        lifetime = int(answer["expires_in"])
    except (TypeError, ValueError):
        return dict(answer)
    return dict(answer, expires_in=max(0, lifetime - age_sec))
