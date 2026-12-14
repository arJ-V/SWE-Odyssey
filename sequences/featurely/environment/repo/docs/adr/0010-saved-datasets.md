# ADR 0010: Saved datasets

Status: accepted (2026-01)

## Context

In December Growth could not say what churn v2 had been trained on: the training set had been built
from a label file someone later regenerated, against runs that had since been restated, and the
Parquet file was gone with a notebook's scratch disk. Risk asked the same question about its refund
threshold study in January. A model is only as explainable as the data it saw.

## Decision

- **A dataset is saved, not just built.** `bin/featctl dataset save NAME --labels CSV --refs ...
  --owner TEAM` builds the training set like `build-train-set` and records its spec in the offline
  store's `meta.datasets`: the label file (a path under `$FEATURELY_HOME`, and its sha256), the refs
  in column order, the **builder rule** it was built under and the rule's **pins** (what it read from
  the offline store), the format, the row count and a content hash of the rows
  (`featurely/datasets/store.py`). The set itself goes to `$FEATURELY_HOME/train/<name>.<format>`.
- **Builder rules are named and only ever added** (`featurely/training/rules.py`). `build-train-set`
  uses `rules.CURRENT`. A change to how training sets pick runs is a new rule, made current; the old
  rule stays, because every dataset saved under it names it.
- **`bin/featctl dataset reproduce NAME`** rebuilds a saved set from its spec, under its recorded rule
  and pins, and compares the content hash. It must keep passing for every saved dataset: models in
  production are audited against them. It names the reason when it cannot (label file gone or
  changed, a ref no longer has an offline definition).
- Names are never reused; specs are never edited or deleted by the tool.

## Consequences

- A rule that changes meaning in place breaks every dataset saved under it; `tests/test_datasets.py`
  covers dispatch on the recorded rule with fixtures.
- Restating runs (a definition change, ADR 0001) changes what a latest-run pin reads. Teams that need
  a dataset to survive a restatement keep the file in `train/` as well; `reproduce` reports the
  mismatch rather than hiding it.
- `dataset diff A B` compares two specs and, when they share labels, their cells.
