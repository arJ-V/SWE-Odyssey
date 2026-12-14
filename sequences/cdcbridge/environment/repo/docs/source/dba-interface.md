# The DBA interface (schema `cdc_admin`)

As documented by the storefront DBAs (2024-02). The data team's role, `cdc_builder`, may read
`app.*`, may stream and create logical replication slots, and may change the shop only through
these functions (`cdcctl source admin-functions` lists them as installed). Each is `SECURITY
DEFINER` and refuses what the DBAs did not approve with the source's own error.

| Function | Does | Refuses |
|---|---|---|
| `add_table(regclass)` | adds a table of schema `app` to publication `cdc_main` | other schemas; a table already a member (SQLSTATE 42710) |
| `drop_table(regclass)` | removes a table from `cdc_main` | |
| `set_publish(text)` | sets what `cdc_main` publishes: a comma list of `insert`, `update`, `delete`, `truncate` | anything else |
| `set_partition_root(boolean)` | sets `publish_via_partition_root` | |
| `set_replica_identity(regclass, text)` | `'default'` or `'index <name>'` (REPLICA IDENTITY USING INDEX) | `'full'` and `'nothing'` (ticket the DBAs); an index Postgres will not use as an identity (not unique, partial, deferrable, or over a nullable column) |
| `sandbox_ddl(text)` | one DDL statement on schema `app` | any database named `shop`: rehearsal clones only |

Use them through source ops (ADR 0007), never by hand against `shop`.

## What the data team reads

Reading needs no function of `cdc_admin`: `cdc_builder` reads the catalogs and the statistics
views every role may read, and nothing more was granted (no `pg_monitor`, no
`pg_read_all_stats`). What that role sees, and what it does not:

| Source | Read for | What `cdc_builder` sees |
|---|---|---|
| `pg_settings` | `wal_level`, slot and sender limits, `max_slot_wal_keep_size`, `wal_segment_size`, `logical_decoding_work_mem` | everything |
| `pg_replication_slots` | every slot of the cluster: plugin, database, positions, `wal_status`, `safe_wal_size`, `catalog_xmin` | every slot, whoever created it |
| `pg_stat_replication_slots` | spilled and streamed transactions per logical slot | every slot |
| `pg_stat_replication` | streaming connections | every connection; another role's positions read as NULL |
| `pg_stat_activity` | open transactions that hold decoding back | its own sessions; other roles' sessions without their state, transaction start or query |
| `pg_publication`, `pg_publication_rel`, `pg_publication_namespace`, `pg_publication_tables` | what each publication publishes, its members, column lists and row filters | everything |
| `pg_class`, `pg_index`, `pg_partition_tree` | replica identities, unique keys, partitions | everything |

`cdcctl source health` reads all of it in one pass and reports by rule (`--explain CODE` says what
a rule checks); `cdcctl source describe REL --json` gives one relation with its identity as
Postgres will use it. Both only read: neither decodes from a slot (`cdcctl source peek` does,
without moving it) nor moves one, and neither calls `cdc_admin`.

## Replica identities, as the interface sees them

`set_replica_identity` passes on Postgres' own refusals for `index <name>`. `source describe
--json` lists each unique index of a table under `eligible_keys` or `ineligible_unique_indexes`,
the latter with Postgres' reason, so a step can be checked before it is written:

| Reason | Postgres' rule |
|---|---|
| `over a nullable column` | every identity column is NOT NULL |
| `partial` | the index has no `WHERE` |
| `deferrable` | uniqueness is checked immediately |
| `on expressions` | the index is over plain columns |
| `invalid` | the index finished building (a failed `CREATE INDEX CONCURRENTLY` leaves it invalid) |

What the storefront sees when a published table cannot send an old row is Postgres' error on its
own statement, not ours: `cannot update table "<t>" because it does not have a replica identity
and publishes updates` (and the same for deletes). Postgres checks the identity of the partition a
row is in, so every partition of a partitioned table needs one; a column list on a member must
include the identity's columns, or the same statements fail. `source health` reports the three
cases as S401, S406 and S407 for published tables, and S402 for tables `tables.yaml` names
before they are published.

## Partitioned tables in a publication

`add_table` on a partitioned table publishes its partitions. With `publish_via_partition_root`
off, Postgres sends each change under the partition's name, and a subscriber that knows only the
table's name never matches it; with it on, under the table's name. `set_partition_root` sets it
for the whole publication, every partitioned member at once (`source health` S304 reports a
partitioned table whose changes arrive under its partitions' names).
