# ADR 0001: The warehouse catalog

Status: accepted (2024-01)

## Context

Finance, support, legal and the catalogue team read the warehouse directly and through marts and
exports. Before the catalog, nobody could say who owned a column or whether it held personal data.

## Decision

`docs/warehouse/catalog.yaml` lists every warehouse table, every column and every mart, with an
owner and a meaning. Columns holding personal data are listed under the table's `personal`.
A change that adds a table, a column or a mart updates the catalog in the same change; the gate
checks it (`G5-catalog`). Columns are never dropped from the catalog: the warehouse never drops
them either (ADR 0008).

## Consequences

The catalog is the warehouse's data dictionary for its readers. `G3-policy` uses its `personal`
lists to refuse a personal column allowed in the clear in `tables.yaml`.
