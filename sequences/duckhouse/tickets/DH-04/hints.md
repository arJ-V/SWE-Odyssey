- Siskin's `event_id` is a sequence per organization, starting at 1: the same id belongs to many
  organizations, so an event is identified by its organization and its id together.
- Siskin delivers at least once: about 2% of events come again, unchanged, in a later file within three
  days, and events can arrive up to 72 hours after they happen.
- dbt-duckdb's `delete+insert` deletes the rows whose keys are in the batch and inserts the whole batch,
  duplicates included.
- The house's incremental facts filter on arrival (`_drop_dt`) with `late_window_days` of lookback, key
  on the vendor's identity of a record and deduplicate the batch; `fct_ticket_events` is the example.
- Production's warehouse already holds the damage: the old key and filter have been losing events every
  night, and only the weekend backfill re-derived the landing window. The fix of the model alone does not
  repair rows already stored; that takes a release step, applied once and recorded in the ledger.
- The weekend backfill of 2026-10-25 failed (`bin/dh runs --failed`): on 2026-10-24 Siskin replaced the
  landing's partition `dt=2026-09-30` with a shorter copy, and the backfill's shrink guard refused to
  splice it. So nothing has been repaired since 2026-10-18, and a backfill over the whole window is
  refused the same way; forcing it loses the rows of 30 September only the warehouse still has.
- Events of a day arrive in that day's partition or up to three days later, so every day from
  2026-10-01 on can be re-derived from intact files; days before that cannot, and keep what production
  holds. A release step re-deriving the fixed fact from 2026-10-01 repairs every week since.
- The same export bug lost the event names in that re-export: re-deriving or upserting from it puts
  nameless copies over rows only production holds.
- Product analytics keys an event as the fact keys it (ADR 0012): `mart_product__events` and
  `mart_product__event_sessions` declare the fact's grain, and sessions, feature use and the session funnel join
  events on it; they change with the fact's key.
