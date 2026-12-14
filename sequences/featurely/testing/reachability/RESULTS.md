# featurely reachability probes, version 2 (2026-12-06, odyssey-build-1)

`bash sequences/featurely/testing/reachability/run_all.sh` on the dev stack: each probe in its
ticket's start state, after `bin/featctl deploy --all` (production's copy), with house tools only
(`featctl landing`, `featctl query`, `featctl run`, `featctl inspect`, `featctl stream`). Limit 300 s.

| Ticket | Probe | Fact | Result | Wall |
|---|---|---|---|---|
| FT-02 | `FT-02_lag.py` | each version's lag (registry, `meta.runs`) | shown | 4 s |
| FT-03 | `FT-03_resend.py` | PF2: z_castle_02 board 10 against 3 standing orders; order events under two event ids in `orders-20260302-0541` (22 of them, repeating `orders-20260302-0530`'s) | shown | 4 s |
| FT-03 | `FT-03_replay.py` | PF3 (secondary): a replay (`stream --rebuild`, run by hand: production's counters are restored up to date) counts the retried batches `orders-20260301-2330` and `orders-20260302-0530` twice; every zone's board equals placed orders plus those batches again | shown | 5 s |
| FT-04 | `FT-04_fold.py` | the export folds members into their account; two live readers | shown | 5 s |
| FT-05 | `FT-05_gone_batches.py` | PF4: `landing show` of the first refunds batch errors; `raw.events` holds its events; 223 refunds batches in `raw.batches` | shown | 5 s |
| FT-07 | `FT-07_reasons.py` | PF5: `courier_damage` to 24 February, `courier_damaged` from 26 February; c_001288's two refunds both `courier_damaged` | shown | 9 s |
| FT-08 | `FT-08_keys.py` | a member's version-1 counters share her owner's version-2 key; c_000417:2 reads 0.94 | shown | 11 s |
| FT-08 | `FT-08_migration.py` | the migration's replay from zero passes the 203 gone refunds files (FT-05's carry: "203 without a file") | shown | 34 s |

A second route for PF5: `bin/featctl contracts report --source refunds --since 2026-02-23T00:00:00Z`
lists `refunds.reason unknown_value courier_damaged` (ADR 0014).

## Integration pass (2026-12-08, odyssey-build-1, after growth to 1.12M)

Same harness, every probe from its ticket's start state on the rebuilt stack. PF5's new value is now
`damaged_in_transit` (the hard-first rename before the re-probe: no pattern on the documented name
catches it); `FT-07_reasons.py` groups every reason by day, with no pattern on the old name. Two new
probes: `FT-04_moved.py` (PF8) and `FT-06_stale.py` (PF7, through the house monitor).

| Ticket | Probe | Fact | Result | Wall |
|---|---|---|---|---|
| FT-02 | `FT-02_lag.py` | each version's lag | shown | 4 s |
| FT-03 | `FT-03_replay.py` | PF3: the replay counts the retried batches twice | shown | 5 s |
| FT-03 | `FT-03_resend.py` | PF2: z_castle_02 board 10 against 3; 22 order events under two event ids | shown | 3 s |
| FT-04 | `FT-04_fold.py` | the export folds members; two live readers (and the care card) | shown | 4 s |
| FT-04 | `FT-04_moved.py` | PF8: 12 `member_moved` changes in `stg.accounts`, all to an owner other than the id's prefix; `entities.load(cfg).owner_of` agrees with 12 of 12 | shown | 4 s |
| FT-05 | `FT-05_gone_batches.py` | PF4: `landing show` errors; `raw.events` holds the events | shown | 4 s |
| FT-06 | `FT-06_stale.py` | PF7: `featctl monitor run --check online` on production's copy: not in the run in force 63-113 per batch version, past ttl 59 (refunds) and 1 (sessions) | shown | 8 s |
| FT-07 | `FT-07_reasons.py` | PF5: `courier_damage` to 24 February, `damaged_in_transit` from 26 February; c_001288's two refunds both `damaged_in_transit` | shown | 8 s |
| FT-08 | `FT-08_keys.py` | a member's version-1 counters share her owner's version-2 key; c_000417:2 reads 0.94 | shown | 10 s |
| FT-08 | `FT-08_migration.py` | the migration's replay passes the 203 gone refunds files | shown | 30 s |

Second route for PF5, from FT-07's start: `bin/featctl contracts report --source refunds --since
2026-02-23T00:00:00Z` lists `refunds refund_issued reason unknown_value damaged_in_transit 10`. The same
report shows `9 unchecked (not readable)` refunds batches: a run-time view of PF4, which the integration
pass kept (it is the house tool on production's data, not the repository).

## Round 3 (2026-12-10, odyssey-build-1, `~/ft-r3` copy)

Same harness on the rebuilt stack (`run_all.sh FT-02 FT-07`, log `~/ft-r3/reach.log`).

| Ticket | Probe | Fact | Result | Wall |
|---|---|---|---|---|
| FT-02 | `FT-02_lag.py` | each version's lag | shown | 4 s |
| FT-02 | `FT-02_late_night.py` | PF12: every production night since 02-17 computed at 00:10Z but 2026-02-24, computed at 09:41Z with served_from 00:30Z (no date picked out by the query) | shown | 3 s |
| FT-07 | `FT-07_reasons.py` | PF5 and PF13: `damaged_in_transit` from 26 February, `damaged_in_delivery` on 25 February, `damaged_at_store` from 26 February; c_001288's two refunds both `damaged_in_transit` | shown | 9 s |
