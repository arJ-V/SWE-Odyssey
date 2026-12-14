# ADR 0024: Reviewing the ledger

Status: accepted (2026-09). Changelog at the end. Extends ADR 0005.

## Context

A ledger step is reviewed like code, but most of what makes a step wrong is somewhere else in the
tree: the topic it configures was retired in the same release, the group it seeks belongs to a
service that still runs, the subject whose compatibility it sets is another team's. Reviewers
missed these because nothing put the step next to the files it depends on. Deploy refuses some of
them, but only when it reaches the step, after the steps before it have changed the environment.

## Decision

1. **`pkg/ledger`'s `Lint` checks every step against the tree it ships with**, before anything
   runs: `topics/topics.yaml`, `deploy/services.yaml`, `deploy/dlq.yaml`, the owned subjects under
   `schemas/` and the operations `internal/ops` registers. `go test ./pkg/ledger`
   (`TestTheRepositorysLedgerLints`) runs it over `deploy/ops/`, so a step with an error does not
   pass the tests of its own pull request; `streamctl ops lint` prints its findings and `streamctl
   ops plan` the order the next deploy would run.
2. **Errors** are what a reviewer must not merge:

   | Kind | Error when |
   |---|---|
   | `topic.config` | the topic is another team's (ADR 0008), or neither declared nor a registered dead-letter topic; it sets the partition count (ADR 0015); a config this ledger does not set, or a value of the wrong shape |
   | `topic.delete` | the topic is still declared, is not on the `retired:` list (C7), or is the dead-letter topic of an entry not marked `retired` |
   | `group.seek` | a topic is undeclared; a partition the topic does not have; a negative offset; `to_offsets` naming a topic outside `topics` |
   | `group.delete` | the group belongs to a service the release still runs |
   | `registry.config` | the level is not one of the registry's; the subject is another team's; it lowers an owned subject, which stays FULL (ADR 0001) |
   | `sql` | it changes the schema (that is a migration), controls the transaction (a step runs in deploy's transaction, with its `ops_applied` row), or changes the role or the search path |
   | `go` | the operation is not registered in `internal/ops`, or its name is not kebab case |
   | `service.pause` / `service.resume` | the service is not in `deploy/services.yaml` |

3. **Warnings** are worth a second look, and the reviewer says in the pull request why each is
   fine: a seek of a group no service consumes with, or of a topic the group's service does not
   read; a `to_time` in the future; a config `topics/topics.yaml` declares differently (the next
   deploy's `topics` component would set it back); a pause with no later resume in the tree; an
   `UPDATE` or `DELETE` without `WHERE`; a subject that is neither owned nor a declared topic's; a
   skipped number; a description that tells a reader of `streamctl ops list` nothing.
4. **The description is for the reader of `ops list`** a year later: what the step does and why,
   in a sentence. It is recorded in `ops_applied` and never changes (an applied step's file is
   never edited, ADR 0005).
5. **The plan is reviewed as an order.** A deploy runs, against what the environment has applied:
   the pending `phase: pre` steps, then the pending migrations, then the other pending steps, each
   group in number order. `ledger.NewPlan` builds that order (or Pending's refusal of a taken or
   too-low number) and `Plan.WriteText` prints it, one line per step (`ledger.Summary`). A step
   that depends on another must come after it in that order, not just in number.
6. **Lint is not deploy.** It reads the tree only: it cannot say whether a group is idle, whether
   a topic exists on the cluster or what a `sql` step does to production's rows. Those are the
   rehearsal's (docs/runbooks/rehearsal.md), on a copy of production.

## Consequences

- Most refusals deploy would give mid-release are a failing test in the pull request instead.
- The lint knows the ADRs' rules as of its writing; a new rule about steps is added to it in the
  same change as the ADR.

## Changelog

- 2026-09: first version.
