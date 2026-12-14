"""Kinds of customer id, and the little an id says by itself (registry/entities.yaml, ADR 0012).

The registry's id kinds are patterns tried in order (`featurely.registry.Registry.id_kind`): `test`
(c_99NNNN, with or without a member suffix), `owner` (c_NNNNNN) and `member` (c_NNNNNN:<n>).
Everywhere else the store treats ids as opaque strings (ADR 0003). This module is the one place that
reads structure into an id, and only for two things:

- leaving internal test accounts out: staging drops them, consumers skip them;
- the owner a member profile was minted for. The accounts service mints a member profile's id from
  the owner it creates it for, `<owner>:<n>`, and never changes it. Where the service has said
  nothing about a profile (one created before it landed its events, or a store with no accounts
  source at all, like the unit tests' fixtures), the profile is on the plan its id names. Once the
  service has said something, the directory (featurely.entities.directory) says where it is, and
  the id no longer does.
"""

from __future__ import annotations

import re

from featurely import registry as registry_module

# A member profile's id as the accounts service mints it: the owner's id, a colon, a number. The
# owner part holds no colon, so `<owner>:<n>:<m>` (no profile the service mints) is nobody's member.
MINTED_MEMBER = re.compile(r"^(?P<owner>[^:]+):(?P<n>[0-9]+)$")
OWNER, MEMBER, TEST = "owner", "member", "test"


class IdKinds:
    """The registry's id kinds of one entity, compiled, tried in the registry's order."""

    def __init__(self, patterns: dict[str, str]) -> None:
        self.patterns = [(kind, re.compile(pattern)) for kind, pattern in (patterns or {}).items()]

    @classmethod
    def of(cls, registry: registry_module.Registry, entity: str = "customer") -> "IdKinds":
        return cls((registry.entities.get(entity) or {}).get("id_kinds") or {})

    def kind(self, entity_id: str) -> str | None:
        """The first kind whose pattern matches the whole id; None for an id of no known kind."""
        for kind, pattern in self.patterns:
            if pattern.fullmatch(entity_id):
                return kind
        return None

    def is_test(self, entity_id: str) -> bool:
        return self.kind(entity_id) == TEST


def kinds(cfg=None, entity: str = "customer") -> IdKinds:
    """The id kinds of `entity` in the repository's registry."""
    from featurely import config
    repo = cfg.repo if cfg is not None else config.REPO
    return IdKinds.of(registry_module.load(repo), entity)


def minted_owner(profile: str) -> str:
    """The owner a profile's id names: `<owner>` for a minted member id `<owner>:<n>`, the id itself
    for anything else (an owner, a test account, an id of no known shape)."""
    match = MINTED_MEMBER.match(profile)
    return match.group("owner") if match else profile


def is_minted_member(profile: str) -> bool:
    return MINTED_MEMBER.match(profile) is not None
