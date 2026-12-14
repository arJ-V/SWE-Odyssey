# Runbook: ship a release

1. Make the change in the tree. Production changes (sets, mixtures, slots, flags, deletions, any
   `lm.*` row) go in a new job `deploy/jobs/NNNN_<name>.yaml` (ADR 0009). Pick the next number
   after the ledger's last: `lmctl jobs list | tail -1`.
2. `lmctl verify` (the gate) and `python -m pytest -q tests`.
3. `lmctl deploy --rehearse`: the whole deploy against a copy of production (a database made from
   the `nanolm_production` template and a clone bucket). Read its output; `--keep` leaves the copy
   for inspection (`PGDATABASE=... NANOLM_BUCKET=... lmctl ...`).
4. `lmctl deploy`. Check the result with the read commands (`data show`, `mixture show`,
   `eval report`, `slots`, ...).

A job runs inside one transaction: if it fails, none of its rows exist (blobs it wrote stay,
unreferenced, until retention removes them). Fix the job and deploy again; never edit a job that
already shipped (the ledger records its hash): write a new one.
