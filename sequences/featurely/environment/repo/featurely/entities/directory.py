"""The account directory: which account each customer profile is on, as the accounts service had said
it by a given moment (ADR 0012).

The accounts service lands family-plan membership changes in the `accounts` source
(docs/contracts/accounts.yaml, staging view stg.accounts). Each names a member profile
(`customer_id`) and an owner (`owner_id`):

    member_added    the profile joins owner_id's plan (the service mints its id from that owner)
    member_moved    the profile leaves its plan for owner_id's plan and keeps its id
    member_removed  the profile leaves owner_id's plan and goes on as an account of its own

Changes are applied in the order they happened: event time, then event id. A batch can land days
after the changes it carries (docs/landing.md), so landing order is not the order of the changes.
The same change delivered twice (a redelivered batch, or a producer that sends a change again) is
applied once, by event id.

What the store knew at t is what had landed before t (ADR 0002, "Known at t"): a Directory made
`at` t applies the changes of batches that landed before t, and of those only the changes that had
happened before t.

owner_of(profile) is the owner of the account the profile is on:

- the owner of the plan its last change put it on;
- the profile itself, once it has left a plan (`member_removed`): it is an account of its own, under
  the id it was minted with;
- with no change at all, the owner its id was minted for (`<owner>:<n>`), or the profile itself
  (featurely.entities.ids.minted_owner). Profiles created before the service landed its events have
  no change, and most profiles never move.

So an id's prefix is where a member profile started, not where it is: fold a member into its account
with owner_of, never by splitting its id.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Iterable

from featurely import clock
from featurely.entities import ids

ADDED, MOVED, REMOVED = "member_added", "member_moved", "member_removed"
TYPES = (ADDED, MOVED, REMOVED)


@dataclasses.dataclass(frozen=True)
class Change:
    """One membership change as landed (one row of stg.accounts)."""

    event_id: str
    type: str
    profile: str            # the member profile (customer_id)
    owner: str              # the owner the change names (owner_id)
    time_ms: int            # when it happened
    landed_ms: int | None = None    # when its batch first landed; None: known whenever asked
    reason: str | None = None
    batch_id: str | None = None

    @classmethod
    def from_event(cls, event: dict, landed_ms: int | None = None, batch_id: str | None = None) -> "Change":
        """A change from a landed event (a line of an accounts batch file)."""
        return cls(event_id=str(event["event_id"]), type=str(event["type"]), profile=str(event["customer_id"]),
                   owner=str(event.get("owner_id") or ""), time_ms=int(event["time_ms"]), landed_ms=landed_ms,
                   reason=event.get("reason"), batch_id=batch_id)

    def known_at(self, at_ms: int) -> bool:
        """Known to a directory made at `at_ms`: landed before it, and happened before it."""
        return (self.landed_ms is None or self.landed_ms < at_ms) and self.time_ms < at_ms


@dataclasses.dataclass(frozen=True)
class Membership:
    """One period of a profile on one account, [since_ms, until_ms); None for an open end."""

    profile: str
    owner: str
    since_ms: int | None
    until_ms: int | None
    via: str                # "minted" (before any change), or the change that started the period

    @property
    def own_account(self) -> bool:
        return self.owner == self.profile

    def covers(self, t_ms: int) -> bool:
        return (self.since_ms is None or self.since_ms <= t_ms) and (self.until_ms is None or t_ms < self.until_ms)

    def describe(self) -> str:
        since = "-" if self.since_ms is None else clock.iso(clock.from_ms(self.since_ms))
        until = "now" if self.until_ms is None else clock.iso(clock.from_ms(self.until_ms))
        where = "its own account" if self.own_account else f"{self.owner}'s plan"
        return f"{self.profile}: {where} from {since} to {until} ({self.via})"


@dataclasses.dataclass(frozen=True)
class Anomaly:
    """A change that did not fit what the directory held. It is applied all the same: the accounts
    service is the source of truth for where a profile is, and its latest word wins."""

    event_id: str
    profile: str
    message: str


class Directory:
    """The accounts as known at `at` (None: every change given, whenever it landed)."""

    def __init__(self, changes: Iterable[Change], *, at: dt.datetime | None = None) -> None:
        self.at = None if at is None else clock.as_utc(at)
        at_ms = None if at is None else clock.to_ms(at)
        self.anomalies: list[Anomaly] = []
        self.ignored: dict[str, int] = {}
        self._timelines: dict[str, list[Membership]] = {}
        first: dict[str, Change] = {}
        for change in changes:
            if change.type not in TYPES:
                self.ignored[change.type] = self.ignored.get(change.type, 0) + 1
                continue
            if at_ms is not None and not change.known_at(at_ms):
                continue
            seen = first.get(change.event_id)
            if seen is None or (change.time_ms, change.landed_ms or 0) < (seen.time_ms, seen.landed_ms or 0):
                first[change.event_id] = change
        self.changes = sorted(first.values(), key=lambda c: (c.time_ms, c.event_id))
        for change in self.changes:
            self._apply(change)

    # --- building ------------------------------------------------------------------------------
    def _apply(self, change: Change) -> None:
        periods = self._timelines.setdefault(change.profile, [])
        current = periods[-1].owner if periods else ids.minted_owner(change.profile)
        on_a_plan = current != change.profile
        if change.type == ADDED:
            if periods and on_a_plan:
                self._anomaly(change, f"added to {change.owner}'s plan while on {current}'s")
            target = change.owner
        elif change.type == MOVED:
            if current == change.owner:
                self._anomaly(change, f"moved to {change.owner}'s plan, which it is on")
            elif not on_a_plan:
                self._anomaly(change, f"moved to {change.owner}'s plan while an account of its own")
            target = change.owner
        else:
            if current != change.owner:
                self._anomaly(change, f"removed from {change.owner}'s plan while on "
                                      + ("no plan" if not on_a_plan else f"{current}'s"))
            target = change.profile
        if not change.owner:
            self._anomaly(change, "no owner_id")
            target = change.profile if change.type == REMOVED else current
        if periods:
            periods[-1] = dataclasses.replace(periods[-1], until_ms=change.time_ms)
        elif change.type != ADDED:
            # Moved or removed before the service ever said it was added: it was on its minted plan.
            periods.append(Membership(change.profile, current, None, change.time_ms, "minted"))
        periods.append(Membership(change.profile, target, change.time_ms, None, change.type))

    def _anomaly(self, change: Change, message: str) -> None:
        self.anomalies.append(Anomaly(change.event_id, change.profile, message))

    # --- reading -------------------------------------------------------------------------------
    def owner_of(self, profile: str) -> str:
        """The owner of the account `profile` is on (an owner, or the profile itself)."""
        periods = self._timelines.get(profile)
        return periods[-1].owner if periods else ids.minted_owner(profile)

    def owner_at(self, profile: str, t: dt.datetime | int) -> str | None:
        """The owner of the account `profile` was on at `t` (by what this directory knows); None
        before the service added it."""
        t_ms = t if isinstance(t, int) else clock.to_ms(t)
        periods = self._timelines.get(profile)
        if not periods:
            return ids.minted_owner(profile)
        for period in periods:
            if period.covers(t_ms):
                return period.owner
        return None

    def history(self, profile: str) -> list[Membership]:
        """The profile's periods, oldest first; one open "minted" period for a profile with no change."""
        periods = self._timelines.get(profile)
        if periods:
            return list(periods)
        return [Membership(profile, ids.minted_owner(profile), None, None, "minted")]

    def profiles(self) -> list[str]:
        """The profiles the accounts service has said something about."""
        return sorted(self._timelines)

    def members_of(self, owner: str, profiles: Iterable[str] = ()) -> list[str]:
        """The member profiles on `owner`'s plan: of the profiles the service has said something
        about, and of `profiles` (any others the caller knows, such as the ids the online store
        holds, which are on their minted plan)."""
        candidates = set(self._timelines) | set(profiles)
        return sorted(p for p in candidates if p != owner and self.owner_of(p) == owner)

    def accounts(self, profiles: Iterable[str]) -> dict[str, list[str]]:
        """`profiles` grouped by account: {owner: [its member profiles among `profiles`]}, sorted.

        Every account with a profile among `profiles` is a key, also when the owner's own id is not
        among them (an account whose only values are a member's); a profile that is an account of its
        own is a key with no members. A member profile appears once, under its owner."""
        out: dict[str, list[str]] = {}
        for profile in sorted(set(profiles)):
            owner = self.owner_of(profile)
            out.setdefault(owner, [])
            if profile != owner:
                out[owner].append(profile)
        return dict(sorted(out.items()))

    def moved(self) -> list[tuple[str, str, str]]:
        """(profile, the owner its id names, the owner of the account it is on) for every profile not
        on the plan its id names: moved to another plan, or removed and on its own account."""
        out = []
        for profile in sorted(self._timelines):
            minted, owner = ids.minted_owner(profile), self.owner_of(profile)
            if owner != minted:
                out.append((profile, minted, owner))
        return out

    def summary(self) -> dict[str, int]:
        own = sum(1 for p in self._timelines if self.owner_of(p) == p)
        return {"changes": len(self.changes), "profiles": len(self._timelines),
                "not_on_their_minted_plan": len(self.moved()), "own_accounts": own,
                "anomalies": len(self.anomalies), "ignored": sum(self.ignored.values())}


# --- the store's directory ------------------------------------------------------------------------

_CACHE: dict[tuple[str, int | None], Directory] = {}


def load(cfg=None, at: dt.datetime | None = None) -> Directory:
    """The directory as known at `at` (default: the house clock), from the offline store's
    stg.accounts. A store with no offline store yet, or one that has never ingested the accounts
    source, has no changes: every profile is on the plan its id names."""
    from featurely import config
    from featurely.entities import store
    cfg = cfg or config.load()
    at = clock.now() if at is None else at
    return Directory(store.changes(cfg, until=at), at=at)


def owner_of(profile: str, *, cfg=None, at: dt.datetime | None = None) -> str:
    """The owner of the account `profile` is on, as known at `at`.

    One lookup: the directory is loaded once per process and moment (without `at`, at the first
    call's house clock) and kept. Code that folds many profiles loads a Directory and asks it."""
    from featurely import config
    cfg = cfg or config.load()
    key = (str(cfg.offline_path), None if at is None else clock.to_ms(at))
    if key not in _CACHE:
        _CACHE[key] = load(cfg, at)
    return _CACHE[key].owner_of(profile)
