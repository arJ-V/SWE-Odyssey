"""The usage page: how much storage the tenant uses against what it bought, and its library in counts.

**The figure.** `used_bytes` is the tenant record's, as it is stored; the portal does not compute
usage, and must not: a second way of adding up storage would disagree with the first, and the
customer would see two numbers. Where the figure comes from is said beside it, in `basis`, so a
client can tell the customer how current it is:

    usage_report    written by the nightly usage report (docs/runbooks/usage-report.md); uploads
                    since its last run are not in it

The basis is a property of the system, not of a tenant. When what keeps `used_bytes` changes, the
basis here changes with it, in the same release, and docs/portal-api.md says what the new one means.

**The library.** Counts of the assets the portal shows (visibility.py), by state and by media type.
They are counts, not sizes: the size of a library is the usage figure above.
"""

from __future__ import annotations

import library

BASIS = "usage_report"
BASIS_NOTE = "As of the last nightly usage report; uploads since then are not counted yet."

# How close to the quota a tenant is warned: `near_quota` at this share of it.
NEAR_QUOTA = 0.9


def account(tenant: dict) -> dict:
    """The storage account as the tenant record holds it."""
    used = tenant.get("used_bytes")
    quota = tenant.get("quota_bytes")
    answer = {"tenant_id": tenant["tenant_id"], "used_bytes": used, "quota_bytes": quota,
              "basis": BASIS, "basis_note": BASIS_NOTE}
    if used is not None and quota:
        share = used / quota
        answer.update(percent_used=round(100 * share, 1), remaining_bytes=max(0, quota - used),
                      near_quota=share >= NEAR_QUOTA, over_quota=used > quota)
    return answer


def counts(tenant_id: str) -> dict:
    held = library.read(tenant_id)
    by_state: dict[str, int] = {}
    by_media: dict[str, int] = {}
    for record in held.records:
        state = record.get("state") or "uploaded"
        by_state[state] = by_state.get(state, 0) + 1
        media = record.get("media_type") or "unknown"
        by_media[media] = by_media.get(media, 0) + 1
    return {"assets": len(held.records), "by_state": dict(sorted(by_state.items())),
            "by_media_type": dict(sorted(by_media.items()))}


def page(tenant: dict, *, with_library: bool) -> dict:
    """`GET /usage`: the account of the tenant record as read for this request (a consistent read,
    caller.py) and, unless asked not to, the library's counts."""
    answer = account(tenant)
    if with_library:
        answer["library"] = counts(tenant["tenant_id"])
    return answer
