# ADR 0014: Replica identity before publishing

Status: accepted (2024-06)

## Context

A table in a publication that publishes UPDATE or DELETE must have a replica identity, or the
source refuses those statements on it: the storefront's own writes fail. That is an outage of the
shop caused by the data team.

## Decision

Before a table is added to the publication it has a replica identity:

- its primary key (REPLICA IDENTITY DEFAULT), or, without one,
- a unique index over NOT NULL columns (`set_replica_identity` with `index <name>`), which is then
  also its merge key in `tables.yaml`.

FULL and NOTHING need the storefront DBAs' approval and are refused by the interface. A table's
replica identity set by the DBAs for another consumer is theirs: we do not change it.
