# 2026-02-17: a resync on the bridge host read a rehearsal clone

**Summary.** An engineer ran an ad hoc `cdcctl resync --table refunds --where ...` on the bridge
host, from a shell where `PGDATABASE` still named a rehearsal clone from earlier `psql` work.
cdcctl takes its connection settings from the identity, and the environment overrides them, so
the resync read the clone. The clone held sandbox edits from the rehearsal: refund statuses
changed with `rehearse sql`. The resync wrote 312 refunds from the clone into production's
`raw.refunds`, stamped with the snapshot's position. The clone is a database in the same cluster,
so that position was newer than every row. Later stream changes corrected 42 of them. The other
270 stayed wrong for two days, until the weekly parity check found them. `refund_rates` for
February was off by 0.4 points in that time.

**What happened.**

- 2026-02-16 An engineer rehearsed a change to refunds in clone `shop_rh_refund_status`. To
  look at the clone with `psql`, they exported `PGDATABASE=shop_rh_refund_status` in a shell on
  the bridge host. (Rehearsals were run on the bridge host at the time, because it had the
  clone's network access.)
- 02-17 09:30 Finance reported refunds that looked stale in the warehouse. The same engineer, in
  the same shell, stopped the bridge and ran `cdcctl resync --table refunds --where "id >
  <boundary>"` to re-read them, then started the bridge again.
- 09:31 The resync read 312 rows from the clone and applied them through the applier, which was
  correct for its input: the snapshot's position was greater than each row's `_cdc_lsn`, so every
  row was replaced.
- 02-17 to 02-19 Refunds that the shop changed again in that time were overwritten by the stream
  with their real values (42 rows). The others kept the clone's values.
- 02-19 06:00 The weekly `cdcctl verify-parity` run reported 270 values that differed on
  `raw.refunds`, all in `status` and `updated_at`.
- 02-19 11:40 A `resync` ops step for the affected key range, read from the shop, shipped in a
  release. Parity was clean afterwards.

**Impact.**

- 270 refunds had a wrong status in the warehouse for about two days, and the history recorded
  312 snapshot reads from the clone, which remain in `hist.refunds_changes` as `r` rows.
- `refund_rates` for February showed 2.9 % instead of 2.5 % for those two days. The
  finance-ledger export does not include refunds and was unaffected.
- The original "stale refunds" report turned out to be a misreading of the mart. It needed no
  resync at all.

**Why.**

- *An ad hoc write on the production host.* The resync was the right tool aimed at the wrong
  database. Nothing in a release went wrong. The change never went through a release.
- *Overridable connection settings.* Environment overrides exist so that tests and rehearsals can
  point cdcctl somewhere else. In an operator's shell they are invisible state.
- *The cluster's identity cannot tell databases apart.* The warehouse checks that it follows the
  right cluster (ADR 0019). A rehearsal clone is in the same cluster by design (ADR 0011), so the
  check passed.
- *The LSN guard trusts the snapshot.* A snapshot read is stamped with the position at which it
  was taken, so that later stream changes win (ADR 0002). From the wrong database, that stamp made
  wrong rows win over right ones.

**What went well.**

- The applier wrote history for every row it changed, so the affected keys and the values they
  had before were known exactly.
- Weekly parity caught it, and it named the column.

**Fixes.**

- In production, a row repair or backfill is a warehouse ops step in a reviewed, rehearsed release
  (ADR 0008; runbook `backfills.md`). The ad hoc `resync` is for working trees and rehearsals.
- Rehearsal work uses `--rehearsal <name>`, which selects the clone, its slot and its warehouse
  copy together (runbook `rehearsal.md`). It never uses a changed `PGDATABASE`. Rehearsals moved
  off the bridge host.
- Operator shells on the bridge host start from the release's identity only, and the host's
  profile unsets the libpq variables.
- Later, with ADR 0020: `cdcctl source health` reports `S203` when the bridge's slot is not in the
  database being read. That is exactly this situation, and `backfills.md` requires a clean `S2xx`
  section before any backfill.
