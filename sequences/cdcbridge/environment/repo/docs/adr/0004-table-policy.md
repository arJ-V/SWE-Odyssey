# ADR 0004: The table policy, default-deny

Status: accepted (2024-01), amended 2025-04

## Context

The shop owns its schema and adds columns without asking the data team. A column copied by
default once put customers' free-text notes into a finance export.

## Decision

`tables.yaml` has one entry per replicated table: `source` (the shop's relation), `key` (ADR
0002, 0014) and `columns`, which decides every source column as one of:

| Decision | In the warehouse |
|---|---|
| `allow` | the value in the clear |
| `hash` | the house keyed hash (ADR 0005); the entry names the mask kind |
| `redact` | a column that is always NULL |
| `exclude` | nothing |

A source column the entry does not decide is redacted (default-deny). Personal data is never
`allow`ed (the catalog's `personal` lists; `G3-policy`). A column that is personal data in some
rows and not in others (a trading name is a person's name for a sole trader, not for a company) is
personal: it may be in the clear only in the rows where it is not personal, and masked in the
others.

Every table the publication carries has an entry; changes for relations without one are skipped
and counted (`cdcctl status`, "skipped relations").

Deletes are not replicated: a row deleted at the source stays in `raw` as it was last seen. The
history (ADR 0009) records a delete the bridge receives.
