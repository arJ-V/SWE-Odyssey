# Runbook: adding a table to the stream

1. Read the table at the source: `cdcctl source describe app.<table>` (columns, keys, indexes,
   replica identity, partitions).
2. It needs a replica identity before it is published (ADR 0014): its primary key, or a unique index
   over NOT NULL columns (a `set_replica_identity` source op). Then an `add_table` source op.
3. A `tables.yaml` entry: source, key, a decision for every column (ADR 0004).
4. A migration creating `raw.<table>` (the entry's columns with their warehouse types, the
   bookkeeping columns, the key as PRIMARY KEY) and `hist.<table>_changes`; catalog entries.
5. A `bootstrap` warehouse op for the table, numbered after the migration.
6. Rehearse, then release.

Bootstrap and resync read a consistent snapshot of the source and stamp rows with its position,
so stream changes after the snapshot always win (ADR 0002). Partitioned tables publish changes
under their partitions' names unless the publication publishes via the partition root.
