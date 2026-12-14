# ADR 0002: The shift ledger

Status: accepted, January 2025

## Context

When a release failed half way we could not tell which statements of a migration had run, and a
second attempt by another engineer sometimes ran beside the first.

## Decision

`shift_ledger` has one row per migration step: `(version, step)` with the step's shift, phase and
operation, its `state` (`running`, `done`, `failed`), the `runner` (`<host>:<pid>`), `attempts`, the
last `error`, and its start and finish times. SafeMigration writes it through a connection of its
own (`Shift::Ledger`), so the row of a failed step survives the rollback of the migration's
transaction.

A migration that did not finish is picked up again by the next release: SafeMigration resumes it
from the ledger instead of starting from scratch.

Two releases never run at once: Rails' migration advisory lock, taken by every `db:migrate` and
`db:migrate:up`, keeps a second runner out.

`bin/shiftctl status` prints the ledger. It is live state, so there is no gate rule for it.
