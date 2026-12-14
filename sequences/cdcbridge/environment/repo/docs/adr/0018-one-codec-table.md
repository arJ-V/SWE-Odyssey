# ADR 0018: One codec table, and every other decoder defers to it

Status: accepted (2026-08)

## Context

ADR 0002 (rule 4) makes the stream, bootstrap and resync decode through the same codec table, so
that one row read by any of them gives the same warehouse value. When that ADR was written, the
codec table (`Codecs.kt` in `modules/core`) covered the scalar types the shop's replicated tables
used, and everything else was kept as the source's text.

Since then we needed to *read* more types than we *store*:

- `cdcctl source describe` and the policy linter (ADR 0017) describe the source's columns by
  type, including the shop's enums and domains;
- message traces used to diagnose the stream (`MessageTrace.kt`) show decoded values, including
  arrays, ranges, intervals, money and network addresses in tables we do not replicate yet;
- reports that compare source values with warehouse values need to parse both the same way.

A second decoder for those types was the easy way. It was also how the previous warehouse ended up
with two answers for the same value: one in its loader and one in its reconciliation script, which
disagreed about trailing spaces in fixed-width codes for two years.

## Decision

1. **The warehouse's values come from the codec table alone.** The bridge decodes tuples through
   `TupleDecoder` and `Codecs`, and nothing else. Bootstrap, resync and the chunked reader (ADR
   0023) read every column as `::text` and decode it through the same table. No inspection
   decoder is ever on the path from the source to `raw` or `hist`.
2. **Inspection decoders consult the codec table first.** `TypeAwareDecoder.kt` decodes a column
   by its type for diagnostics and reports. For every type the codec table knows, it asks the
   codec table and returns that answer unchanged. It has its own logic only for types the codec
   table keeps as text. When the codec table learns a type, the inspection decoder follows at once,
   with no second edit.
3. **Composite types hand their elements to the codec table.** An array's elements
   (`ArrayText.kt`), a range's bounds (`RangeCodec.kt`) and money's amount (`MoneyCodec.kt`, as a
   numeric with the currency's fraction digits) are scalars of types the codec table knows. The
   composite decoder parses the structure: brackets, quoting, bounds, the currency symbol. It
   passes each scalar to the table. A scalar's representation is therefore defined in one place
   and tested in one place (`ScalarCodecsTest`, `ArrayAndRangeTest`).
4. **A decoder that cannot be sure refuses.** Interval output in the `sql_standard` style is
   ambiguous without the column's fields, so `IntervalCodec.kt` refuses it with an error naming
   the setting instead of guessing. A network literal is parsed as a literal only, never resolved.
   A type no decoder knows stays text, as the source printed it.
5. **Type names come from the source.** The enum registry (`TypeRegistry.kt`) takes names from
   pgoutput's Type messages and kinds from the catalog (`TYPE_QUERY`, `ENUM_QUERY`). A domain
   decodes as its base type. `PgTypeCatalog.kt` lists every built-in type of Postgres 16 by OID, so
   a type is named by its OID, never by matching the text of a value.
6. **Protocol details live beside the decoder.** The length and field table of every pgoutput
   message (`MessageLayout.kt`) is the same table the decoder's exact length checks use. A trace
   can explain a frame that does not parse, field by field, without a second reading of the
   protocol.

## Consequences

- A change to how a type is stored is a change to `Codecs.kt` and its tests, and nothing else in
  `modules/core`. Every reader, writer and diagnostic sees it in the same build. A change that
  needs the same edit in two decoders is a change to this ADR.
- The type mapping to DuckDB (`SchemaMap.kt` in `modules/policy`) decides column types. The codec
  table decides values. The two are reviewed together, because a value the table produces must fit
  the column the map creates.
- Inspection output may show more than the warehouse keeps. A trace of an unreplicated table's
  range column is a diagnostic, not a promise that the warehouse could store it.
