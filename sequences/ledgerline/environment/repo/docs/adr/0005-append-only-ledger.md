# ADR-0005: The ledger is append-only and has one writer

Status: accepted (amended when the posting queue replaced synchronous captures, when settlement
became the second writer, and when the maintenance path replaced maintenance postings, ADR-0018)

## Decision

- An entry in `ledger_entries` is never updated and never deleted. A wrong posting is corrected
  by a further posting that reverses it.
- Only the ledger's registered writers write `ledger_entries`: `ll-poster` and, for settlement
  entries, `ll-settlement-post` (ADR-0012). Their roles, `ll-poster-role` and
  `ll-settlement-post-role`, are the only roles whose policy allows writes to that table, in the
  repository and in every account. Both write through the same helper (ADR-0006).

## The back-office writer

`ll-capture-sync` (POST /capture-sync) predates the queue and writes entries itself, under its
own role. It is tolerated until the back office has moved to `/captures`; `gate/config.yaml`
carries an exemption for its role. The exemption goes when the function goes
(`runbooks/decommissioning.md`).

## Maintenance

Changes to entries that move no money go through the maintenance path (ADR-0018).

## Consequences

`ledgerctl verify` (rule `H5-append-only`) reads the policy documents in `iam/`: a role that is
not a registered writer and can write `ledger_entries` fails it, and so does any role that can
delete from the table. Writers are registered in `gate/config.yaml`. Adding a writer is a design
decision, not a configuration change.
