# ADR 0005: Audit

Status: accepted, February 2024; amended January 2025 (products audited by the app)

## Decision

Every change to an audited table is recorded in `audit.audit_events`: the table and row, the action
(`insert`, `update`, `delete`), what changed (for an insert every column, for an update the columns
whose value changed with their new values, for a delete every column of the old row; an update that
changes nothing is not recorded), the actor, and the time. One event per changed row, with the actor
that made the change.

`db/audited_tables.yml` lists the audited tables and how each is audited:

- `by: trigger`: the legacy trigger made by `create_audit_trigger`, an `AFTER INSERT OR UPDATE OR
  DELETE FOR EACH ROW` trigger calling `audit_record_change()`. It takes the actor from the session
  setting `crateline.actor`.
- `by: app`: the model includes `Auditable`, which writes the same event from its callbacks with
  `Crateline::Current.actor`. Products, since 2025: a table no SQL outside the app writes.

Actors: `key:<api key id>` for a request, `job:<job class>` for a job, `shift:<shift id>` for a
backfill. The actor is set per request: `ApplicationController` tags the session with
`Crateline::Actor.tag!` before the action and resets it after.

Some columns never appear in clear: the trigger writes `"[redacted]"` for a column marked with
`redact_in_audit` (a comment on the column).

`bin/shiftctl verify` checks `db/audited_tables.yml` (rule A1): `by:` is `trigger` or `app`; a trigger
table has a migration that creates its trigger; an app table's model includes `Auditable`.

The trail belongs to the platform team's `audit_owner`: the app may add events and read them, never
change or delete one.
