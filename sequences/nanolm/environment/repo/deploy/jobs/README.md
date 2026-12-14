# Release jobs

Every change to production artifacts or registry rows ships as a job in this directory
(ADR 0009; runbook docs/runbooks/release.md):

    deploy/jobs/NNNN_<name>.yaml

`lmctl deploy --component jobs` applies, in number order, every job not yet in the ledger
(`lm.jobs_applied`), each once and inside one transaction, and records it. Deploy skips a job the
ledger already records with the same name and content, so shipped jobs stay here until a cleanup
release prunes them; the ledger is the history (`lmctl jobs list`). A number is never reused:
deploy refuses a new job whose number is at or below the ledger's last number.

## Format

```yaml
summary: one line for the ledger
kind: py            # or sql
steps:              # kind py: house ops from nanolm/jobs/ops/, in order
  - op: build_set
    args: {source: wiki, batches: [raw/wiki/2026-04-28]}
sql: |              # kind sql: statements on lm.* rows (no DDL: schema changes are migrations)
  UPDATE ...
```

An op is a function registered in `nanolm/jobs/ops/` (the registry is `REGISTRY` in
`nanolm/jobs/ops/__init__.py`). A job that needs something no op does adds an op first.
Rehearse before shipping: `lmctl deploy --rehearse` runs the whole deploy against a copy of
production and throws the copy away.
