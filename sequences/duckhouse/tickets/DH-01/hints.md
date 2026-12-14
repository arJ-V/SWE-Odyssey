- Tallybird writes its wall-clock times (`effective_at`, `issued_at` and the like) in Dublin local time,
  which is an hour ahead of UTC in summer; `recorded_at` carries its own `+00:00` offset and must be read
  as such, not as Dublin time.
- An immediate plan change has `effective_at = 1900-01-01 00:00:00` (Tallybird's "no time") and takes
  effect when it was recorded. Tallybird writes `-999` for "no number" (flat plans have no seats) and
  `N/A` for "no text" (a cancellation has no plan).
- When Tallybird corrects a subscription event it sends the same `event_id` again with a higher
  `_revision`; a withdrawn event comes back with `status = voided`. Only the latest revision counts.
- Trials and the internal plan cost nothing; flat plans cost their list price whatever the seats.
- The house: every column a staging model reads is declared in the source YAML with its kind, clock and
  sentinels, and converted or cleaned through `to_utc_ts` and `clean_sentinel`; a column named like a
  registered metric is read from the metric's model; dashboards list their columns in the exposures.
- A sum of `decimal(18,2)` is `decimal(38,2)`: the finance marts' contracts want it cast back.
- Revenue movements read MRR through one model, `mart_movements__mrr_basis` (ADR 0010); once `mrr` is a
  registered metric, a column named like it is read from `mtr_mrr` (ducklint `H4-metric`), the basis included.
