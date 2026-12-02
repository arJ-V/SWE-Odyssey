# ADR 0003: asset states and how they change

Status: accepted

## Context

An asset is worked on by several functions, and the messages that drive them are delivered at
least once: a storage event or a queue message can arrive twice, and a task can be retried
after it already did its work. Two writers that each read a record and write it back will
sooner or later undo each other.

## Decision

An asset is in exactly one state:

| State | Meaning |
|---|---|
| `uploaded` | Registered; the bytes have not been examined |
| `probed` | The upload was examined and accepted |
| `rendering` | Renditions are being produced |
| `ready` | Every rendition that applies was produced |
| `partial` | Usable, but one or more renditions are missing |
| `failed` | The upload was refused or rendering failed; `failure_reason` says which |
| `deleted` | Removed by its owner |

The allowed moves are the table `TRANSITIONS` in `common/assets.py`. Every change of state goes
through `transition()` in that module. It writes with a condition on the `version` the caller
read (and on the state it is leaving), and adds one to `version`. When the condition fails it
raises `Conflict` and nothing is written; for a caller that was re-delivering old news that is
the expected outcome, not an error.

Attributes that are not the state (a rendition's key, for instance) may be set without a
transition, by a function in `common/` that touches only its own attributes.

## Enforcement

`mvctl verify`, rule `H3-transitions`: DynamoDB write calls outside `common/`, a function in
`common/` other than `transition()` and `create()` that writes `state`, a move to a state that
is not declared, and a `transition()` that lost its version condition.
