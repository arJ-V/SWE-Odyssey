# ADR 0002: One state graph, one way to move along it

Status: accepted

## Context

A claim is touched by half a dozen functions and by people. We have had claims approved twice,
claims that went from `denied` back to `in_review` because of a late message, and audit trails
with holes. Each time some function had written `state` on its own.

## Decision

`model/claim_states.yaml` is the state graph: the initial state, the terminal states, and for
every move `from -> to` the functions that may make it.

Every change of a claim goes through `common/claims.py`:

- `create()` writes a new claim in the initial state.
- `transition(claim_id, to, changes=..., detail=...)` checks that the graph has the move for the
  calling function, writes the new state together with `changes` conditionally on the claim's
  `version` (and raises the version by one), and publishes a `ClaimStateChanged` event on
  `cf-bus`. A function that finds the claim in a state it did not expect gets `InvalidTransition`
  instead of overwriting someone else's work.
- `annotate()` sets attributes that are not part of the state, with the same version check.

Nothing else writes the claims table. The audit trail (`claim_audit`) is built from the events and
from nothing else, so a claim changed some other way has a hole in its trail.

## Consequences

- A new state or move is first a change to `model/claim_states.yaml`, then code.
- `claimctl verify` fails when a file other than `common/claims.py` writes the claims table
  (`H2-claims-writes`), when a function's code asks for a state the model does not have
  (`H2-state-model`), and when the role files do not match the model: a function that makes a move
  must hold write access to the table, and no other role may (`H2-claims-roles`).
- Exceptions are listed in `gate/waivers.yaml` with their reason. There are two: the seed, which
  writes finished history into an empty environment, and fast track, which is older than this
  decision.
