# Backups and restores

## What is backed up

- **Postgres:** continuous WAL archiving and a base backup every night, kept 30 days. Everything that
  matters is here: configuration, events, deliveries, the logs, the ledger, leases, cursors.
- **NATS JetStream:** not backed up. Its streams carry jobs and broadcasts that can be rebuilt from the
  database: a delivery in flight whose job is lost is taken back by the sweep when its lease runs out
  (ADR 0002), and workers reload configuration by version, not by broadcast (ADR 0001).
- **`RELAY_SEAL_KEY`:** in the secret store, versioned. Without it, sealed values (signing secrets,
  sink tokens) cannot be opened: a restore without the key is a restore without endpoints.

## Restoring to a point in time

1. Stop every relaybox process (`relayctl down`). A process running against a database that moves back
   in time acts on rows that no longer mean what it thinks.
2. Restore the database to the chosen time.
3. Check what the restore did to time-based state:
   - **The platform clock** moves back with the database. Schedules, cooldowns and expedite lanes
     follow it; nothing needs fixing.
   - **Leases** (`singletons`) restored from the past may name holders that are not running, with
     leases already over in real time: the first process to ask takes them (ADR 0010). Check `relayctl
     status` after `up`.
   - **Cursors** (the meter's, sinks' acknowledged seqs) move back with the rows they count: the meter
     counts again what it had counted after the restore point, and sinks receive again what they had
     acknowledged after it. Tell finance and the tenants with sinks which window may be repeated; both
     deduplicate by day and by seq.
4. Start the processes (`relayctl up`) and watch `relayctl top` until dispatching and the background
   work look normal.

## Practising

A restore is rehearsed every quarter on staging, from production's backup, with the seal key from the
secret store. The rehearsal's notes go into the operations channel.
