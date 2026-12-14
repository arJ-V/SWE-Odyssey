# ADR 0015: the tenant console changes tenants with an audit trail

Status: accepted

## Context

Tenant records hold what account management agreed with each customer: plan and quota, the
contract (ADR 0009), the customer's own key (ADR 0010), the watermark stamped into its previews.
They used to be edited with one-off scripts that read a record and wrote it back whole. That lost
changes twice: a quota raised by one script was put back by another that had read the record
earlier, and a usage figure written between a script's read and its write was overwritten with the
old one. When a customer asked why its contract said what it said, nobody could tell who had
changed it or when.

## Decision

Tenants are changed through the tenant console: the AdminAPI (`services/admin`, function
`mv-admin`) and the `mvctl` commands in `tools/console/` that call it (docs/runbooks/console.md).

- **Named attributes, conditionally.** A change names the attributes it changes and what each held
  when the change was decided on. It is written with a condition on each of them, so a change made
  from an outdated view is refused (`409 stale`) and nothing is written. No console code writes a
  whole tenant record over the stored one.
- **Usage is not the console's.** `used_bytes` is never written by the console, by any route
  (`common/audit.py`, `PROTECTED`). A quota change writes `quota_bytes` only.
- **Every change is recorded with it.** The change and its audit entry (operator, reason, time, and
  each changed attribute before and after) are one DynamoDB transaction, in `common/audit.py`, the
  only module that writes tenant records for the console. A change without an operator
  (`X-Operator`) or a reason is refused. Things the console does that change no record (an image
  stored) are recorded as notes.
- **Wording is data.** Contract clauses are stored exactly as entered, one clause per change, and
  the console never interprets them (ADR 0009 says where a reading belongs).
- **Keys are registered, not created.** The console checks that an alias resolves to an enabled
  symmetric key that no other tenant holds, on a tenant that has stored nothing yet; it never
  creates, changes or removes a key.
- **The record is the pointer.** The tenant's `watermark` is read wherever it points, on every
  request. The console stores images it is given in the branding bucket (`mv-branding`), named by
  their SHA-256 under the tenant. They are tenants' images, not asset files, so the asset key
  grammar (ADR 0002) does not describe them; `services/admin/branding.py` is the one place their
  names are made and read.

## Consequences

The audit trail (table `audit`, keyed by subject and a time-ordered entry id; index `by-operator`)
answers "who changed this, when and why" for every console change, and an entry keeps the exact
before and after, an absent attribute recorded as absent. Nothing else writes the trail.

Changes that are not account management's (data a release changes for every tenant, usage) do not
go through the console: they are release steps (ADR 0011) or the work of the code that owns them.

## Enforcement

`mvctl verify` (rule `H3-transitions`): catalog writes only in `common/`. Review, and the console's
tests (`tests/console/`): no route writes `used_bytes`; the published routes are the function's;
clause wording reads back byte for byte.
