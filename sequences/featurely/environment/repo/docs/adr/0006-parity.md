# ADR 0006: Training/serving parity

Status: accepted (2025-06)

## Decision

`featctl parity-check [--at ISO] [--sample N] [--ref REF]...` compares, for a sample of entities of
each online version, the value the SDK serves at `--at` (default: the house clock) with the value a
training set built for that moment would hold. Any difference is a `MISMATCH` line, and the command
exits 1; usage errors exit 2.

- The sample is `featurely.yaml` `parity.sample` entities per version (200), drawn with a seed made
  from the date of `--at`, so a day's checks are repeatable; a `--sample` at least as large as the
  population checks every entity.
- The population of a batch version is the entities of its latest run. Streaming versions have no
  offline definition and are skipped (`SKIP ...: no offline definition`); a streaming version that
  gets one is checked over the entities with counters in its view.
- The job `parity-nightly` runs it every morning (`deploy/schedule.yaml`).

```
parity customer_avg_basket_30d@1 at 2026-03-02T06:00:00Z: 200 checked, 0 mismatched
SKIP zone_orders_today@1: no offline definition
MISMATCH customer_sessions_30d@1 c_001877 online=7 offline=0
parity: 6 ref(s), 1 mismatched value(s)
```

## Consequences

Parity compares two readers. When it disagrees, one of serving and training is wrong for that
entity and moment; runbooks/on-call.md has the first steps.
