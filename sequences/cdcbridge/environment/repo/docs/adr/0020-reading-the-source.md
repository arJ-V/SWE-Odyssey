# ADR 0020: Reading the source: catalog views, one snapshot, nothing touched

Status: accepted (2026-09)

## Context

The shop database belongs to the storefront team (ADR 0007). The data team holds one login there,
`cdc_builder`. It can read `app`, use the DBA interface, stream from a slot and create databases
for rehearsals. It cannot change the shop's tables or publication except through `cdc_admin`.

Over the years we wrote several ways to look at the source: `cdcctl source slots`, `source
publications` and `source describe`, ad hoc `psql` sessions, and scripts in people's home
directories. Each answered one question. None answered "is the source in a state the bridge can
follow, and will it stay in one?", which is what on call and release reviewers need. The scripts
also did things a look should not do. One created a slot to "test decoding" and left it behind.
Another ran `ANALYZE` on a shop table to get row estimates, which is the storefront DBAs' decision,
not ours.

## Decision

`cdcctl source health` (`SourceHealth.kt` in `modules/source`, rules in `HealthRules.kt`) and
`cdcctl source describe --json` (`RelationDescription.kt`) are the data team's tools for reading
the source's replication state. They follow these rules:

1. **Catalog and statistics views only.** They read `pg_settings`, `pg_replication_slots`,
   `pg_stat_replication`, `pg_stat_replication_slots`, `pg_stat_activity`, `pg_publication*`,
   `pg_class`, `pg_index`, `pg_inherits` and `pg_constraint`, as the builder role sees them. They
   read no rows of `app`, and they run nothing that writes, analyses or locks beyond what a
   catalog read takes.
2. **Every slot is left as it was found.** The health rules report a slot's state: its role,
   position, retention, `wal_status`, activity and `catalog_xmin`. They create no slot, read no
   slot's changes, and never advance or drop one. Moving a slot is the bridge's, for its own slot
   (ADR 0003); dropping one is the rehearsal commands', for rehearsal slots (ADR 0011). A slot of
   another consumer is reported with the role `other`, and what happens to it is its owner's
   decision.
3. **One snapshot.** A health run reads everything in one `REPEATABLE READ, READ ONLY` transaction
   (`SourceSnapshot.kt`). Slots are read before the current WAL position, so a slot is never shown
   ahead of the WAL it is measured against.
4. **The role's view is the report's view.** When the builder role cannot see something, for
   example other roles' transactions without `pg_read_all_stats`, the report says so (`S502`). It
   does not claim the thing is absent. The data team does not ask for more rights to fill a
   report.
5. **Findings, not fixes.** Each finding is one line with a stable code (`S1xx` settings, `S2xx`
   slots, `S3xx` the publication against `tables.yaml`, `S4xx` replica identities, `S5xx`
   activity), a severity and its subject. `--explain CODE` prints the reason and the reference.
   The tool prints no SQL to run and calls no `cdc_admin` function. Changes to the publication
   and to identities remain source ops steps (ADR 0007, 0014), reviewed and rehearsed.
6. **Membership is computed, not remembered.** Which tables the publication carries, and whether a
   partitioned table is published as its root or as its partitions, is read from the source every
   time (`PublicationDetail.kt`, `Membership.kt`). It is compared with `tables.yaml` as
   `PolicyTableRef.of(policy)` reads it. No file in the tree records what the publication holds.
   The source is the record.

The exit codes follow `cdcctl policy lint` (ADR 0017): 1 on an error, and with `--strict` on a
warning too.

## Why not more

- **Row counts and sizes per table** would need `pg_class.reltuples` at best, and `ANALYZE` to be
  right. Neither is ours to run, and a stale estimate looks more precise than it is. The chunked
  reader's progress line shows the estimate where there is one, and nothing where there is none
  (ADR 0023).
- **Reading the warehouse too** would make the tool a reader of two systems, and its findings
  would depend on which warehouse it was pointed at. `cdcctl status` is the command that puts the
  bridge's slot and the warehouse side by side; `source health` reports the source alone.
- **A watch mode** belongs to the metrics (ADR 0027), which a scraper keeps over time.

## Consequences

- A release review attaches `source health --section publication --section identity` for any
  change that adds a source ops step. On call starts from `source health --section slots` when
  disk or lag alarms fire (runbook `slot-hygiene.md`).
- The rehearsal form (`cdcctl --rehearsal x source health`) reads the clone's database. The clone
  is in the same cluster, so its slot findings include every slot of the cluster, production's
  included. Those are reported, never touched.
- The integration tests (`SourceHealthIntegrationTest`) create a scratch database of their own and
  temporary slots only, and drop both. A test that needs a permanent slot is a design problem.
