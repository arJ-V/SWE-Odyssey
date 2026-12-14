# The processor's dispute report

Besides its notifications (ADR-0017), the processor sends a daily dispute report
(`disputes/<day>.csv`): every dispute it opened, updated or decided that day, with its status as the
processor states it. `ll-processor-files` compares each one with what the ledger holds for it
(`services/processor_files/processor_chargebacks.py`) and keeps the result in `processor_disputes`.

```sh
bin/ledgerctl chargebacks list --status not_held
bin/ledgerctl chargebacks show dp_...
```

## Rules

- A dispute is matched to its capture by the charge id, then to the capture's dispute postings:
  transactions of the capture's merchant account, of a type whose posting rule has a leg on the
  `held` account, naming the capture (and the dispute, when they carry its id). The type's stage is
  read from its legs: into `held` holds, out of `held` back where it came from releases, out of
  `held` anywhere else gives up. No type is named in code.
- What is held for a dispute is what its holds moved less what its releases and losses moved,
  whichever ledger accounts they moved.
- Open disputes must be held in full (`held`; else `hold_differs` or `not_held`). A won or lost one
  must be released or given up and hold nothing (`released`, `lost_posted`; else
  `decision_not_posted`). A closed inquiry holds nothing (`closed`).
- The report counts holds per currency: disputed and open, held for the open ones, held in all.
  With no `held` account in the posting rules nothing can be held, and every open dispute is
  `not_held` (the answer says `holds_supported: false`).
- A dispute in another currency than its capture, or for a charge we have no capture of, is
  reported and raised, never matched by amount.
- `show` checks a reported dispute again against the ledger as it is now and writes nothing.
- The report does not post. Postings for disputes come from the notifications, never from this
  report.
