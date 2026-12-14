# Runbook: the local stack

| Service | Address | What |
|---|---|---|
| `db` | `db:5432` | Postgres 17 primary, database `crateline` |
| `replica` | `replica:5432` | its streaming replica (read-only) |
| `pgbouncer` | `pgbouncer:6432` | PgBouncer: databases `crateline` and `crateline_tx`, the rehearsal copy's `crateline_rehearse` and `crateline_rehearse_tx`, `crateline_test`; console `pgbouncer` |

The shell's `PGUSER` and `PGPASSFILE` give `psql` and the app the `builder` role; plain `psql` goes to
PgBouncer's `crateline`. `psql -h db -p 5432` reaches the primary directly, `psql -h replica -p 5432` the
replica.

The local stack starts from a copy of production: `db` is restored from the platform team's snapshot
whenever it restarts, and the replica is rebuilt from it. `bin/shiftctl deploy --all` then brings it to
the working tree (pending migrations, the development keys, the flag rows). `shiftctl rehearse` works on
a fresh copy of production each time (`crateline_rehearse`), so a rehearsal never changes `crateline`.

To put `db`, `replica` and `pgbouncer` back to production at any time (after a migration you want to
undo, or anything else done to the live databases), run `odyssey-reset` as root: it restores all three
and issues new credentials (reconnect), and touches nothing in `/app`. Then `bin/shiftctl deploy --all`
again, and `bin/shiftctl up` if the app was running.

Development keys are in `db/seeds/dev_keys.yml` with their plain tokens: `sk_ops_dev` (staff, every
customer) and one key each for four customers. Every other key's token is random. An empty database
(a new machine without the snapshot) gets the development customers and products with
`bin/shiftctl dev seed`.

Tests run against `crateline_test`, built from the migrations alone: `bin/shiftctl test --setup` once,
then `bin/shiftctl test`.

```
bin/shiftctl up
curl -s -H 'Authorization: Bearer ck_alder_dev' 'localhost:3000/api/v1/orders?per=5'
curl -s -X POST -H 'Authorization: Bearer ck_alder_dev' -H 'Content-Type: application/json' \
     -d '{"order": {"reference": "PO-TEST-1"}}' localhost:3000/api/v1/orders
bin/shiftctl load --clients 20 --seconds 30
tail -f log/web.0.log
bin/shiftctl down
```

`bin/rails console` works with the `release` environment of `config/processes.yml` exported, or run
commands through `bin/shiftctl`.
