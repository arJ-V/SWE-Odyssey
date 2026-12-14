# ADR 0007: Incremental facts

Status: accepted (2026-02); amended 2026-06 (landing retention and the weekend backfill)

## Context

Rebuilding every fact from every drop each night stopped fitting in the window. Incremental models
fixed that and introduced a new failure: nightly numbers that differed from the weekend's rebuild.

In June 2026 Siskin moved us to its standard plan, which keeps 35 days of event files in our landing.
A fact's rows older than that can no longer be rebuilt from files: production's warehouse is the only
place they exist.

## Decision

An incremental fact:

- **filters on arrival**, not on event time: a nightly run reads the drops whose `_drop_dt` is no
  earlier than `late_window_days` (the project variable) before the newest drop the fact holds, so
  records that arrive late are picked up;
- **keys on the vendor's own identity of a record** (`unique_key`);
- **deduplicates the batch** on that key, keeping one delivery;
- **gives on a nightly run exactly what a rebuild from the same drops gives**, and a second run with
  nothing new changes nothing;
- **never re-reads older drops** on a nightly run. A vendor's re-export of an old file reaches the
  warehouse at the weekend backfill, not on a nightly run;
- **declares where its files land and its event time** (`meta.landing`, `meta.event_time`), which the
  backfill reads.

**Retention.** Siskin keeps 35 days of event files in the landing; other vendors keep everything. A
fact's rows older than its landing window cannot be re-derived, so `--full-refresh` of such a fact is
never run on production. The weekend backfill (`bin/dh backfill`) re-derives the window only, with the
fact's full-build branch, and leaves older rows as they are. It refuses to splice a partition that now
holds fewer rows than the fact loaded from it (the shrink guard): splicing would lose rows only the
warehouse still has.

`fct_ticket_events` is the reference implementation.

## Consequences

Nightly runs read a few days of files. Late records are in by the next night; re-exports of old files
wait for the weekend. Rehearse a nightly run, and a backfill, on a copy before changing a fact
(docs/runbooks/nightly-runs.md). A change that must repair stored rows ships as a release step
(ADR 0008).
