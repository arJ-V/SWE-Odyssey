# shelf

A small catalogue service: items and how many of each are on hand.

- `cmd/shelf/` the HTTP service (Go, `database/sql` with lib/pq).
- `db/migrations/` schema changes, applied in order, each once; `db/seed/` the sample catalogue.
- `bin/shelfctl` deploys (`deploy --all` or `--component schema|seed|service`), checks the
  house rules (`verify`, see `docs/conventions.md`) and runs the service (`serve`).

Postgres connection settings come from the PG* environment variables. Stock movements arrive
from the warehouse system in `warehouse.stock_moves` (one row per movement, `delta` positive for
goods in, negative for goods out); this service reads that table and never writes it.
