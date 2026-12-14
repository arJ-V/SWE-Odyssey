# Ops ledger

One SQL file per live step, `NNNN_name.sql`, applied once per environment in name order by
`bin/shelfctl deploy --component ops` (recorded in `ops_applied`). See `docs/conventions.md`.
