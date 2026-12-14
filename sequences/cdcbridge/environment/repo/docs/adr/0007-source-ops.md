# ADR 0007: Source changes through the DBA interface and a ledger

Status: accepted (2024-02)

## Context

The storefront team owns the shop database. Its DBAs granted the data team a small interface,
schema `cdc_admin` (`docs/source/dba-interface.md`), and nothing else: the builder role cannot
alter the shop's tables or publication directly.

## Decision

Changes to the publication and to replica identities are numbered steps in `source/ops/`
(`NNNN_name.yaml`, `kind:` one of the interface's operations), applied once by `cdcctl deploy
--component source_ops` through `cdc_admin` and recorded in `cdc_state.ops_applied` in the shop
database. Steps applied everywhere are pruned from the tree; deploy refuses a number at or below
the highest applied one. Kinds: `add_table` (`table` or `tables`), `drop_table`, `set_publish`
(`publish`), `set_partition_root` (`value`), `set_replica_identity` (`table`, `identity`:
`default` or `index <name>`).

`G4-source-ops` refuses any other kind.
