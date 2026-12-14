# ADR 0006: Unchanged TOASTed values

Status: accepted (2024-03)

## Context

Postgres stores large values (TOAST) out of line. When an UPDATE does not change such a value,
pgoutput does not resend it: the new tuple carries an "unchanged" marker (`'u'`) for the column,
whatever the table's replica identity.

## Decision

An unchanged marker keeps the warehouse's existing value for that column. It is not a value: it
is never written as NULL, in `raw` or in `hist`.
