# Runbook: removing resources

Last reviewed: 2026-03

Removing a module call, or changing what makes a resource's address, plans a destroy. In a protected
environment the no-destroy gate refuses it without a waiver (ADR 0003); in an unprotected one it is
applied as planned, without a word. Some destroys are the point of a change. Others lose data, or worse,
lose it later and silently: `docs/postmortems/2024-02-20-audit-key-scheduled-for-deletion.md`.

## Rules

1. **A destroy is decided, never a side effect.** Every `delete` in a plan, in any environment, is named
   in the change's description with the reason it is wanted. A plan whose destroys are not all named is
   not applied, in dev either.
2. **Moving is not destroying.** A resource that changes address inside a stack (a renamed module call, a
   module version with other addresses) keeps its object with a `moved` block; one that changes stack moves
   through a migration (ADR 0006, `docs/runbooks/state-operations.md`). A plan of a move shows no destroy;
   if it does, the move is wrong.
3. **Stopping management is not destroying.** A `removed` block takes an object out of a stack's state and
   leaves it running (ADR 0003: not a destroy). It is used when the object stays and something else will
   manage it, and the change says what.
4. **Data goes before its store.** A bucket with objects, a table with items, a queue with messages is
   emptied, exported or drained by its owners first, and the store is removed in a later change. A bucket
   module's `force_destroy` stays off: a bucket that still holds objects fails its destroy, which is the
   check we want.
5. **Keys are never destroyed by a plan.** Destroying a KMS key schedules its deletion: nothing fails
   until the window runs out, and then everything encrypted with it is gone. A key is retired in steps
   that each wait: nothing new is encrypted with it, the data it protects is re-encrypted or deleted,
   then it is disabled and watched for failures for a full cycle of the data's readers, and only then
   scheduled for deletion, in a reviewed change with the owning team and security.
6. **Roles go with their job, policies with their grant.** A role whose job is retired leaves in the same
   change (ADR 0018). Renaming an inline policy is a delete and a create (`docs/runbooks/iam-grants.md`).
7. **Outputs go last.** An output another stack reads is removed only after every reader has moved and
   been applied (ADR 0014).
8. **Dev is not a place to try destroys.** Dev is unprotected and applied first, so a destroy that
   would be refused in prod is applied in dev before anyone reads prod's plan. Read dev's plan as if it
   were prod's.
9. **A whole stack is removed in its own changes**: its resources first (by the rules above), then its
   directory, then the environment from the service's catalog entry (`docs/runbooks/catalog-changes.md`).
   Its state object stays in the versioned state bucket; nothing deletes state objects or their versions.

## Waivers for wanted destroys

A destroy in prod that is really wanted gets a waiver (`docs/runbooks/waivers.md`): the exact addresses
and the exact action list, the reason, the ticket, and the owning team's approval in review. The
waiver's change is the one that removes it again once the destroy has been applied, or the waiver is
retired in the next change to its file (ADR 0012).

## Refused in review

- A destroy of a resource that holds data, in the same change that stops writing to it.
- A key in any `delete` line.
- A rename "for consistency" of anything that holds data, without a `moved` block or a migration.
- `force_destroy = true` on any bucket that has ever held an object someone needs.
