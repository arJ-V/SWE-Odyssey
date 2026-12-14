# ADR 0009: Release jobs

Status: accepted (2025-09)

## Decision

* Every change to production artifacts or registry rows is a **job**: `deploy/jobs/NNNN_<name>.yaml`
  with `kind: sql` (statements on `lm.*` rows) or `kind: py` (steps naming ops registered in
  `nanolm/jobs/ops/`), and a one-line `summary` (gate: `H5-job-number`, `H5-op-registered`).
* `lmctl deploy --component jobs` applies jobs not yet in the ledger `lm.jobs_applied`, in number
  order, each once and inside one transaction, and records them. A job the ledger already has (same
  name and content) is skipped.
* **Numbers are never reused.** The ledger is the history (`lmctl jobs list`); deploy refuses a new
  job numbered at or below the ledger's last number:
  `job 0003_x: number 0003 already used by applied job 0003 (see lmctl jobs list)`.
* **Registry migrations change schema only** (gate: `H5-migration-rows`); rows ship as jobs.
* Rows and blobs made by hand (psql, the store's API) are not releases: they are not in the ledger
  and the next restore of production does not have them.
* Rehearse first: `lmctl deploy --rehearse` deploys the tree against a copy of production.
