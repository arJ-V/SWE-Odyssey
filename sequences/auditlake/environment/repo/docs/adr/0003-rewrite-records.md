# ADR 0003: A part changes only through a record

Status: accepted

## Context

Sometimes the content of a part has to change after it was written: a duplicate has to go, events
were filed in the wrong place, the retention period has passed. If the object were simply replaced
or deleted, the chain of `adr/0002` would break, and rightly so, because an unexplained change is
exactly what the chain exists to expose.

## Decision

The content of an existing part changes only by adding a **record** to the index. A record is an
index item whose sort key is the part's key, `/m`, and a two-digit sequence number: the first
record of part `00007` is `00007/m01`, the next `00007/m02`. Like every index item it is written
once.

| Field | Meaning |
|---|---|
| `kind` | `rewrite`: the object was replaced. `expired`: the object was removed, with every stored version of it. `repair`: see below |
| `prev_hash` | The hash of the state this record replaces: the part's `sha256`, or the `sha256` of the record before this one |
| `sha256` | The hash of the object after the change. An `expired` record keeps the hash of the object it removed (`sha256` equals `prev_hash`) |
| `count`, `min_ts`, `max_ts` | Describe the content after the change (0 and empty strings when nothing is left) |
| `reason`, `written_at` | Why and when |

So a part's history reads `00007` → `00007/m01` → `00007/m02`, each link naming the hash before it,
and the stored object always hashes to the last link. The part's own item is not touched, and the
parts after it keep pointing at its original hash.

A `repair` record corrects bookkeeping, not content. It leaves the object alone, points at a hash
already recorded for the part, and carries `relinks`: a map from the sort key of an earlier record
of the same part to the `prev_hash` that record should have had. Verification uses the corrected
value. No tool writes `repair` records today; the kind exists so that an operator can put a
partition right after an incident without rewriting history.

All of this goes through one function, `common/partition.py:mutate()`. It is given the part and a
function from the part's current events to the events to keep; it replaces the object and writes
the record. Nothing else writes to the lake bucket or the index: `lakectl verify` (rule
`H3-single-writer`) reports any other code that does.

## Consequences

- Removing an object by hand, or an index item, leaves a partition that does not verify.
- A reader that wants the current content of a part must look at the part's newest record, not
  only at the part's own item.
- `mutate()` writes `rewrite` records. Nothing removes parts yet, so nothing writes `expired`.
