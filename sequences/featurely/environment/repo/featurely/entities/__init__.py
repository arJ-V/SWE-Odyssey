"""Entities and accounts (ADR 0012): which account a customer id is on, and erasure.

    from featurely import entities

    directory = entities.load(cfg)                 # the accounts as known at the house clock
    directory.owner_of("c_001234:2")               # the owner of the account that profile is on
    directory.accounts(profiles)                   # {owner: [member profiles]} for a set of profiles
    entities.fold(values, plans, {ref: "sum"})     # account rows from profile values, a rule per ref
    entities.owner_of("c_001234:2", cfg=cfg)       # one lookup (a directory loaded once and kept)

A customer id is a profile: an account owner's (c_NNNNNN), or a family-plan member profile's
(`<owner>:<n>`, minted from the owner the profile was created for). Every profile orders, browses
and is refunded on its own and has features of its own; an account is an owner and the member
profiles on its plan. The accounts service lands the plans' membership changes in the `accounts`
source: a member added, a member removed (it goes on as an account of its own), a member moved to
another owner's plan (it keeps its id). So the owner a member id names is where the profile
started, and the directory, not the id, says where it is now. Readers that want accounts (the
nightly export, customer care's reports) fold profiles with owner_of.

Erasure (featurely.entities.erasure; tools/erase_customer.py; docs/runbooks/erasure.md) removes one
customer's data from the landing area, the offline store, the online store and the nightly artifacts.
"""

from featurely.entities.directory import ADDED, MOVED, REMOVED, Anomaly, Change, Directory, Membership, load, owner_of
from featurely.entities.fold import RULES as FOLD_RULES, fold
from featurely.entities.ids import IdKinds, kinds, minted_owner

__all__ = ["ADDED", "FOLD_RULES", "MOVED", "REMOVED", "Anomaly", "Change", "Directory", "IdKinds", "Membership",
           "fold", "kinds", "load", "minted_owner", "owner_of"]
