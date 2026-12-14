# Terms history

`merchant_terms` holds one row per merchant: its current terms (ADR-0010). How they got there is
in the console's audit, one entry per change under `terms:<merchant id>`.
`bin/ledgerctl terms-history` puts the two together (`common/console_terms_history.py`).

```sh
bin/ledgerctl terms-history mer-example                    # every structured field, then every change
bin/ledgerctl terms-history mer-example --since 2026-01-01
bin/ledgerctl terms-history mer-example --check            # does the audit account for every version?
bin/ledgerctl terms show mer-example                       # the row itself, contract text included
```

## What it shows

- **Every structured field**: first those of the standard terms (`contracts/default_terms.yaml`),
  then any other top-level field the merchant's row has. For each: the value now, the standard
  value, and its state: `standard`, `contracted` (differs from the standard), `not in the standard
  terms`, or `missing` (the standard terms define it and the row does not have it). Then the change
  that last named the field, or the change that created the terms.
- **The changes**, oldest first: version, time, team, action (`terms.create`, `terms.update`,
  `terms.clauses`) and the names of the fields or clauses changed.

## Rules

- **What the audit cannot say.** The audit names the fields a change touched, not their old
  values. The history tells you who set the current value and when; for an earlier value, ask the
  team that changed it.
- **A field added to the standard terms** appears for every merchant at once, as `missing` on
  rows written before it. Code reading it must not rely on the row having it.
- **Clauses.** Contract clauses are listed by name only; their text is in the row as legal wrote
  it (`terms show`). The console does not interpret clauses (ADR-0010) and neither does this view.
- **`--check`** reports versions without an audit entry, or an audit ahead of the row. The
  console writes the row and its audit entry in one transaction, so either means the row was
  written some other way: find out how before trusting the history.
