# ADR-0005: The ledger is append-only and has one writer

Status: accepted (amended when the posting queue replaced synchronous captures)

## Decision

- An entry in `ledger_entries` is never updated and never deleted. A wrong posting is corrected
  by a further posting that reverses it.
- Only `ll-poster` writes `ledger_entries`. Its role, `ll-poster-role`, is the only role whose
  policy allows writes to that table.

## Legacy writer

`ll-capture-sync` (POST /capture-sync) predates the queue and writes entries itself, under its
own role. It is tolerated until the back office has moved to `/captures`; `gate/config.yaml`
carries an exemption for its role. The exemption goes when the function goes
(`runbooks/decommissioning.md`).

## Maintenance postings

Now and then an entry has to gain or lose an attribute that is not part of the posting itself
(a re-encoding, a derived attribute). That is not a correction of money and a reversing entry
would be wrong for it. Such a change is a *maintenance posting*:

- it is declared as a rule in `contracts/posting_rules.yaml` with `amends` instead of `legs`,
  listing the attributes it may `set` and `remove`;
- it is applied by `ll-poster`, the ledger's writer, through `ledger_write.amend()`, which
  refuses any attribute the rule does not list and can never touch what makes an entry an
  entry (account, sequence number, transaction, side, amount, time);
- it reaches the poster the way every posting does, as a posting request of that type.

The rule of the 2025 re-keying of `entry_id` was removed again when that migration was done;
none is registered today.

## Consequences

`ledgerctl verify` (rule `H5-append-only`) reads the policy documents in `iam/`: a role that is
not a registered writer and can write `ledger_entries` fails it, and so does any role that can
delete from the table. Writers are registered in `gate/config.yaml`. Adding a writer is a design
decision, not a configuration change.
