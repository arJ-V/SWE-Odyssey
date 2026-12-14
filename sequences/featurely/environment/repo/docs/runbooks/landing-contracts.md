# Runbook: landing contracts

```
bin/featctl contracts report [--source S] [--since ISO] [--until ISO] [--json]
bin/featctl contracts check BATCH_ID
bin/featctl contracts show SOURCE
```

The contracts are `docs/contracts/<source>.yaml` (ADR 0014). The `contracts-nightly` job reports the
previous UTC day's batches to each owner.

## Reading a report

| Kind | Means | Usually |
|---|---|---|
| `missing` | a required field is absent or null | a producer release dropped or renamed it |
| `type` | the value has the wrong JSON type | a number sent as a string, or the reverse |
| `unknown_value` | a string outside the field's enum (shown) | a new value: ask the owner whether it is new or a mistake |
| `pattern` | an id that does not look like one | test data from a staging producer |
| `range` | a number outside its bounds | timestamps in seconds instead of milliseconds |
| `unknown_type` | an event type the contract does not list (shown) | a new event the store ignores until someone wants it |
| `unknown_field` | a field nobody declared | harmless; add it to the contract if a feature will read it |
| `rule` | a cross-field rule failed | out-of-order fields, e.g. a cancellation before its order |

`first .. last` is the span of the events' own times, and `e.g.` names up to three batches: start
with `bin/featctl landing show <batch>`.

## When a report flags something

1. Ask the owner (the contract's `owner`; the channel is in the file's header) whether the change is
   intended.
2. If it is, change the contract in a reviewed commit and find every reader of the field:
   `rg <field>` over `features/`, `featurely/stream/handlers/`, `consumers/` and `models/`. A feature
   whose meaning depends on the field may need a new version or an amendment
   ([fix-a-published-feature.md](fix-a-published-feature.md)).
3. If it is not, the owner fixes the producer; events already landed stay as they are (ADR 0005:
   batches are immutable), so features computed from them may need a note in the incident log.
