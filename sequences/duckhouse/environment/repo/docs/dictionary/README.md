# Data dictionary

One page per area of the warehouse: what one row of each model is, what it reads and what reads it. The rules
behind the models are the ADRs (`docs/adr/`); the column descriptions are in each model's YAML, which the build
checks. These pages are the map between the two.

| Page | Models | Rules |
|---|---|---|
| [core.md](core.md) | staging, calendars, accounts, revenue, the facts, finance, the board, the metric layer, the legacy rollup, seeds | ADRs 0001-0008, docs/metrics/definitions.md |
| [movements.md](movements.md) | `models/marts/movements/`, `int_movements__*` | ADR 0010 |
| [receivables.md](receivables.md) | `models/marts/receivables/`, `int_ar__*`, `int_deferred__*` | ADR 0011 |
| [product.md](product.md) | `models/marts/product/`, `int_product__*` | ADR 0012 |
| [exports.md](exports.md) | `exports/*.yml`, `models/marts/exports/` | ADR 0013 |
| [cs.md](cs.md) | `models/marts/cs/`, `int_cs__*` | ADRs 0010-0012 (inputs) |
| [sales.md](sales.md) | `models/marts/sales/`, `int_sales__*` | ADR 0006, ADR 0010 |
| [support.md](support.md) | `models/marts/support/`, `int_support__*`, `int_plover__assignment_periods` | ADR 0007 (the fact) |

Words used across the pages are in docs/glossary.md.

## Conventions of these pages

- A model's heading carries, in brackets, the dashboard (exposure) or file (export) that reads it, or
  `internal` for a mart only other models read (ADR 0004).
- "One row per ..." is the model's `meta.grain`, in words. The grain test (`dh_grain`) is what makes it true.
- Readers are named where they are another area's models, because that is what a change has to keep working.
  The list that is always right is the manifest's: `bin/dh lineage <model>`.
- Money is USD at the month's rate (conventions C3), instants naive UTC, months and weeks by conventions C2,
  "today" the business date (conventions C4), unless a page says otherwise.

## Keeping them right

A change that adds a model, changes what one row of a model is, or adds a reader in another area, changes the
area's page in the same change. A page that disagrees with its models is a defect of the page: the YAML and
the SQL are what the warehouse does.
