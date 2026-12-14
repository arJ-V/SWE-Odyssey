# The feature registry

`registry/` holds what the store serves and who reads it (ADR 0001):

| File | What |
|---|---|
| `features/<name>.yaml` | One feature: its entity, view, owner, description and versions |
| `views.yaml` | Views: groups of features stored together per entity online |
| `entities.yaml` | Entities and their kinds of id |
| `consumers.yaml` | Each consumer and the versions it reads ([consumers.md](consumers.md)) |
| `registry.lock` | Written by `featctl publish`: each published version's hash and slot |
| `key_vectors.yaml` | Golden vectors of the key encoder and codec, and the probe ids (ADR 0003) |

## Refs and names

A ref names one version of one feature: `<name>@<k>`, for example `customer_sessions_30d@1`. Its
run table is `snap.<name>__v<k>` and its column in a training set is `<name>__v<k>`.

## A feature file

```yaml
entity: customer
view: customer_core
owner: growth-ml
description: App sessions the customer started in the 30 days before the cutoff.
versions:
  1:
    status: published           # draft | published | deprecated
    dtype: int                  # int | float64 | money | bool | string
    mode: batch                 # batch | streaming
    window: 30d                 # <days>d, or all
    online: true                # served from the online store
    ttl: 48h                    # how long a run may be served (batch); none for streaming
    lag: 30m                    # batch: a run is served from its cutoff + lag (ADR 0002)
    missing_value_policy: zero  # zero | "null" | constant (with fill_value), ADR 0004
    sql: features/customer_sessions_30d/v1.sql
```

`lag` is when the version's nightly job has its run loaded, not part of what the run holds: it is
not in the definition hash. A streaming version has no `lag`.

A streaming version has `stream: {inputs: [...], aggregation: ...}` instead of (or besides) `sql`,
and a handler module `featurely/stream/handlers/<name>_v<k>.py` (ADR 0007). Quote `"null"`: an
unquoted `null` is YAML's empty value.

`bin/featctl registry list` lists every version with its lock state; `registry show REF` shows one,
its definition hash and its lock entry.

## Publishing

A version is served once it is published: its status is `published` and it has an entry in
`registry/registry.lock`, which `bin/featctl publish REF` writes. A published version is immutable
in meaning; see ADR 0001 and [runbooks/fix-a-published-feature.md](runbooks/fix-a-published-feature.md).
Deploy computes nothing for a draft.
