# Changelog

The store's notable changes, newest first, by the month they shipped. The decision behind each is
its ADR; a feature version's own record is its entry in `registry/registry.lock` (`published_at`,
`amendments`), which `bin/featctl registry show REF` prints. Model changes are Growth's and Risk's
and are recorded in the model files (`models/`), not here.

## 2026-02

- **The ops board as a service** (ADR 0015). The zone directory `consumers/ops_board/zones.yaml`
  (desks, zones, crews, neighbours, thresholds) replaces `board.yaml`'s zone list. New subcommands
  of `run ops_board`: `board`, `zones`, `zone`, `desks`, `check`, `page`, `snapshot`, `history`,
  `serve`; an HTTP API under `/v1/` and a server-rendered page; the board's own history under
  `$FEATURELY_HOME/ops_board/history/`; job `ops-board`. `run ops_board [--json]` is unchanged.
  `tools/zone_directory.py` for the people who edit the directory.

## 2026-01

- **Saved datasets** (ADR 0010). `meta.datasets`; `featctl dataset save|list|show|reproduce|diff`;
  named builder rules with pins (`featurely/training/rules.py`). `build-train-set` builds under the
  current rule; `dataset save` records the rule and what it read, so a saved set rebuilds to the same
  rows.
- **The scoring framework** (ADR 0011). `featurely/scoring/` (input specs, transforms, logistic
  models, scorecards, rule packs, jobs with manifests, diffs); `featctl score`; `models/specs/`,
  `models/rules/`, `models/jobs.yaml`. Jobs `basket-score` (Growth's basket propensity scorecard) and
  `refund-watch` (Risk's watchlist, out of a notebook). Customer care's account card,
  `consumers/care_card` (job `care-card`). Consumers `basket_propensity`, `risk_watchlist` and
  `care_card` declared.
- **Entities and erasure** (ADR 0012). The accounts service's membership events are ingested as
  source `accounts` (`raw.account_owners`, `stg.accounts`); `featurely.entities` (the directory,
  `owner_of`, `fold`); the export's account rows use the directory. Erasure of one customer across
  the landing area, the offline and online stores and the nightly files: `tools/erase_customer.py`,
  `docs/runbooks/erasure.md`.
- **Direct readers** (ADR 0013). `clients/go/featread` for Risk's order service and
  `clients/ts/featread` for the board's web page, ports of the key encoder and codec; H3-vectors runs
  all three implementations. The featctl release ships pinned Go and Node. Consumer `ops_board_web`
  declared.
- **Landing contracts** (ADR 0014). `docs/contracts/<source>.yaml`, owned by the producers;
  `featctl contracts report|check|show`; job `contracts-nightly`.
- **Monitoring: drift against saved datasets** (ADR 0009 amended). The drift check's reference is the
  latest saved dataset holding the version; it samples every view of the version's entity.
- **Retiring the nightly CSV export** decided (ADR 0008). Not done.

## 2025-12

- **Feature monitoring** (ADR 0009). `featurely/monitor/` (freshness, online, counters, nulls,
  drift, parity), rules in `deploy/monitors.yaml`, `featctl monitor`, job `monitor-nightly`
  ([postmortem 2025-12-09](postmortems/2025-12-09-stream-consumer-stopped.md)).

## 2025-11

- **Streaming features** (ADR 0007). The consumer (`featctl stream`, job `stream`), rebuilds, the
  handler API `featurely/stream/api.py`. `zone_orders_today@1` published on 24 November; dispatch's
  board (`consumers/ops_board`) reads it through the SDK.
- **Slots in the lock; the tool split from the store** (ADR 0001 amended). Each published version's
  slot is recorded by `featctl publish`; deploy refuses a version whose slot or definition differs
  from its lock entry. featctl becomes the platform team's release at `/opt/featurely-tools`, run by
  `bin/featctl`; commands that belong to the system are plugins in `deploy/commands.yaml`.
- **Key-format migration** (ADR 0003 amended). `KEY_FORMAT` in `featurely/online/keys.py` and
  `fl:_sys:key_format` in the store; deploy's `online` component migrates a store of another format.

## 2025-10

- `customer_days_since_last_order@2` published on 6 October; version 1 deprecated, offline only
  ([postmortem 2025-09-22](postmortems/2025-09-22-days-since-last-order.md)).
- The support staging view reads `topic` ([postmortem 2025-10-14](postmortems/2025-10-14-support-topic-field.md)).

## 2025-08

- The online store's Redis user may use `fl:` keys only and no administrative command; tools walk
  keys with `SCAN` (`tools/redis_top.py`) ([postmortem 2025-08-26](postmortems/2025-08-26-online-store-flushed.md)).

## 2025-07

- Risk's features: `customer_avg_basket_30d@1` and `customer_refunds_90d@1` published on 14 July,
  the second in its own view, `customer_refunds`. Risk's rules engine (`consumers/risk_rules`) reads
  them through the SDK, Risk's order service at their slots.

## 2025-06

- **Training/serving parity** (ADR 0006). `featctl parity-check`, job `parity-nightly`.
- Notebooks open the offline store read-only; `featctl query`
  ([postmortem 2025-06-10](postmortems/2025-06-10-offline-store-locked.md)).

## 2025-05

- **Missing values** (ADR 0004). One `missing_value_policy` per version, applied only by
  `featurely/policy.py`; the SDK returns filled values. `customer_support_tickets_90d@1` published on
  19 May.

## 2025-04

- **The online layout** (ADR 0003). Every key built by `featurely/online/keys.py`, every value
  encoded by `featurely/online/codec.py`, golden vectors in `registry/key_vectors.yaml`. Replaces the
  2024 layout of one string key per entity and feature (`featurely/legacy/online_v0.py` still reads
  it for old notebooks).

## 2025-03

- **Time and runs** (ADR 0002). UTC everywhere, one clock (`featurely.clock`), "known at",
  half-open windows, one run per UTC day per version, and the serving rule. The first versions
  published on 3 March: `customer_sessions_30d@1` and `customer_days_since_last_order@1`.

## 2025-02

- **The registry and publishing** (ADR 0001): a feature is a file, a version is a pinned ref,
  publishing locks it.
- **The landing protocol** (ADR 0005): manifests and batch files per source.

## 2024

- The nightly loader computed whatever the SQL said that night and wrote string keys
  (`feat:<entity_id>:<feature>`); `tools/backfill_v0.py` filled history tables for notebooks. The
  nightly CSV export was written for Analytics' notebooks.
