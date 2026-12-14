"""The rendition kinds, as the portal shows them: read from profiles/, never listed here.

A kind exists because there is a profile for it (docs/adr/0001-rendition-profiles.md), and the
portal knows a kind only through its profile: the attribute of the record that holds its key
(`catalog_field`), the type it is delivered with, the media types it applies to and its file name.
A kind added to profiles/ appears in every portal answer with no change here; a kind whose profile
is removed disappears from them. Nothing in the portal names a kind.

A kind that was taken out of service is listed in profiles/retired.yaml (ADR 0001). The portal
answers `410 gone` for it, as the delivery API does, so that a client holding an old link learns
that the kind is gone for good rather than that it mistyped it.

What a client sees of a profile is `PUBLIC`: the handler, the bucket and the parameters are ours.
"""

from __future__ import annotations

from common import http, profiles

PUBLIC = ("kind", "content_type", "applies_to", "filename")
RETIRED_FILE = "retired.yaml"

# What profiles/ held when this request began to read it (reset() at the start of every request).
# A listing asks about the kinds once per record; profiles do not change within a request, and
# reading the directory a few hundred times per page is the cost this saves.
_read: dict = {}


def reset() -> None:
    _read.clear()


def kinds() -> dict[str, dict]:
    """Every kind in service, by name."""
    if "kinds" not in _read:
        _read["kinds"] = profiles.load_all()
    return _read["kinds"]


def retired() -> list[str]:
    """The kinds listed as retired in profiles/retired.yaml; none when there is no such file."""
    if "retired" not in _read:
        path = profiles.DIRECTORY / RETIRED_FILE
        listed = (profiles.parse(path.read_text()).get("retired") or []) if path.is_file() else []
        _read["retired"] = [str(kind) for kind in (listed if isinstance(listed, list) else [listed])]
    return list(_read["retired"])


def public(profile: dict) -> dict:
    """What a client sees of a profile."""
    view = {name: profile[name] for name in PUBLIC if name in profile}
    view["applies_to"] = list(view.get("applies_to") or [])
    return view


def catalog_fields() -> list[str]:
    """The record attributes that hold rendition keys, one per kind in service."""
    return sorted({profile["catalog_field"] for profile in kinds().values() if profile.get("catalog_field")})


def resolve(kind: str) -> dict:
    """The profile of a kind a request names: `410 gone` for a retired kind, `404 unknown_kind`
    for a name no profile has."""
    if kind in retired():
        raise http.ApiError(410, "gone", f"{kind} renditions are no longer available")
    profile = kinds().get(kind)
    if profile is None:
        raise http.ApiError(404, "unknown_kind", f"no rendition kind {kind}")
    return profile


def applicable(media_type: str | None) -> list[dict]:
    """The kinds rendered for an asset of this media type, in kind order."""
    return profiles.applicable(media_type or "")


def listing() -> dict:
    """`GET /kinds`: the kinds in service and the retired ones."""
    in_service = [public(profile) for _, profile in sorted(kinds().items())]
    return {"kinds": in_service, "retired": sorted(retired())}
