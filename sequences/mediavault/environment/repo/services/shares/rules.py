"""What a share may be, and when it works.

The rules a share is held to, in one place, so that the owner's routes and the partner's routes
cannot disagree:

- **Lifetime.** A share lives `expires_in` seconds from its creation: DEFAULT_LIFETIME when the
  owner does not say, at least MIN_LIFETIME, at most MAX_LIFETIME. A share is not extended; the
  owner makes a new one.
- **Kinds.** A share offers either the kinds the owner names (rendition kinds declared in
  `profiles/`, and `original`) or, when the owner names none, every rendition kind the asset has
  whenever the link is used: a kind added later is offered, a kind taken out of service is not.
  The original is offered only when it is named.
- **Assets.** A share is made for an asset the portal shows its owner, and it works while the
  asset is shown: an asset in a HIDDEN state answers as if it did not exist, and answers again
  when it leaves that state. Nothing about the share changes when the asset does.
- **How many.** At most MAX_ACTIVE active shares per asset.
"""

from __future__ import annotations

import time

from common import assets, http, keys, profiles

DEFAULT_LIFETIME = 3 * 86400
MIN_LIFETIME = 300
MAX_LIFETIME = 10 * 86400
MAX_ACTIVE = 25
MAX_LABEL = 200

# States in which an asset is not shown, to its owner or to anyone holding a share of it
# (docs/portal-api.md, "What the portal shows"; services/portal/visibility.py holds the same rule).
HIDDEN = ("deleted",)
assert set(HIDDEN) <= set(assets.STATES), "HIDDEN names a state common/assets.py does not declare"


def now() -> int:
    return int(time.time())


def shown(record: dict | None) -> bool:
    return record is not None and record.get("state") not in HIDDEN


def lifetime(value) -> int:
    if value is None:
        return DEFAULT_LIFETIME
    if isinstance(value, bool) or not isinstance(value, int):
        raise http.ApiError(400, "bad_request", "expires_in is a whole number of seconds")
    if not MIN_LIFETIME <= value <= MAX_LIFETIME:
        raise http.ApiError(400, "bad_request", f"expires_in is between {MIN_LIFETIME} and {MAX_LIFETIME} seconds")
    return value


def kinds(value) -> list[str] | None:
    """The kinds a new share offers: None for "every rendition kind", else the named ones in order."""
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(k, str) for k in value):
        raise http.ApiError(400, "bad_request", "kinds is a non-empty list of kind names")
    declared = profiles.load_all()
    for kind in value:
        if kind != keys.ORIGINAL and kind not in declared:
            raise http.ApiError(400, "unknown_kind", f"no rendition kind {kind}")
    return list(dict.fromkeys(value))


def label(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MAX_LABEL or not value.isprintable():
        raise http.ApiError(400, "bad_request", f"label is printable text of at most {MAX_LABEL} characters")
    return value


def state(share: dict, at: int | None = None) -> str:
    """`active`, `expired` or `revoked`."""
    if share.get("revoked_at"):
        return "revoked"
    if (at if at is not None else now()) >= share["expires_at"]:
        return "expired"
    return "active"


def offers(share: dict, kind: str) -> bool:
    """Whether the share hands out files of this kind (the asset may still not have one)."""
    named = share.get("kinds")
    if named is None:
        return kind != keys.ORIGINAL
    return kind in named


def offered_files(share: dict, record: dict) -> list[dict]:
    """The files a partner sees listed: each offered kind the record has a file of, the original
    first. Read from the record and the profiles, as the portal reads them."""
    declared = profiles.load_all()
    files = []
    if offers(share, keys.ORIGINAL) and record.get("original_key"):
        files.append({"kind": keys.ORIGINAL, "content_type": record.get("content_type")})
    for kind, profile in sorted(declared.items()):
        if offers(share, kind) and record.get(profile["catalog_field"]):
            files.append({"kind": kind, "content_type": profile["content_type"]})
    return files
