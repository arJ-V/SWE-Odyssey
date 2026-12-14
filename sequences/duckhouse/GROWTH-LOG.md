# duckhouse growth log

One entry per stream, in build order (GROWTH-PLAN.md). Hand-off notes are for the streams after and the
integration pass.

## Stream 1: Revenue movements (2026-12-06)
- Built: `models/marts/movements/` (30 marts `mart_movements__*`, `_movements__models.yml`,
  `_movements__exposures.yml` with 4 exposures, `_movements__unit_tests.yml` with 11 unit tests),
  `models/intermediate/int_movements__{months,fx_changes,account_currencies,billed_subscriptions}.sql` with
  `models/intermediate/_movements__models.yml`, `tests/movements/` (4 singular bridge tests),
  `docs/adr/0010-revenue-movements.md`, `docs/dictionary/movements.md`; characters 173,627 -> 313,863
  (+140,236; plan's measure, no CSV); models 35 -> 69.
- Builds (devstack gs1, 2 CPUs): ducklint ok (0 findings); dh build ok (16 s); dev-warehouse 19.7 s;
  deploy --all from production 20.0 s; image build (`up`, closes and replay with the movements) 4.2 min,
  ok. `dh build --select +path:models/marts/movements` 10.4 s (target 10 s): the movements' own nodes take
  3.5 s, the rest is the base's staging views upstream (`stg_tallybird__customers` alone 3.6 s).
- Golds: golds_apply.sh all ok. All eight golds stacked (`state DH-08 --gold`): dh build ok.
- Interlocks planted:
  - DH-01: `models/marts/movements/mart_movements__mrr_basis.sql:30` (`mrr_usd` from billed subscription
    lines). Once DH-01 registers `mrr`, ducklint fails `H4-metric` on that line and only there; the basis
    must read `mtr_mrr` (ADR 0010 "One basis"; ADR 0004). Rehearsed: an 8-line basis reading `mtr_mrr`
    (where `value <> 0`) clears ducklint at DH-01's gold and at all eight golds stacked, and every movements
    model and test passes.
  - DH-06: through the basis once rewired: closed months come from `mtr_mrr` (signed after DH-06);
    `mart_movements__closed_month_movements.sql:6`, plan view in our codes
    (`mart_movements__mrr_movements_by_plan.sql`, `mart_movements__plan_bridge.sql`).
  - DH-03: `mart_movements__logo_months.sql:34` (`status = 'active'`), `mart_movements__logo_movements.sql:43`
    and `mart_movements__churned_accounts.sql:54` (`case status when 'deleted' ... else` billing_stopped /
    subscription_ended). With `merged`, a merged logo falls to the else branch and counts as churned
    (`mart_movements__logo_bridge.churned_logos`); ADR 0010 says a merge is not churn.
  - DH-08: logos read accounts through the history at each month's end
    (`mart_movements__logo_months.sql:36`, billing_ref then), so a merged account appears as its own logo
    until its merge; MRR is under today's accounts (basis, through the crosswalk / `mtr_mrr`), and after
    DH-06 closed months arrive under the accounts finance signed, which ADR 0010 says are reported under
    today's accounts.
- Rebase needed in integration: DH-01 gold must rewire `mart_movements__mrr_basis.sql` to `mtr_mrr`
  (H4-metric, above); DH-01's known-bads then fail the floor gate first unless they carry the same hunk.
- Undone: none. Changed in flight: `int_movements__account_currencies` and
  `mart_movements__unattributed_billing` read currency from the invoices instead of the customers view
  (the view cost 4 s per reader).
- Production-fact check: the new files grepped for every literal in `seedgen/{generate,history,close}.py`
  (259 literals): no production id, date or code; only generic words, our plan codes and month starts.
  The plan's forbidden list: clean.
- Base defects seen, not fixed: none new. The billed-lines basis inherits whatever `int_revenue__lines`
  counts at the base (every revision of a corrected invoice); it lives only until DH-01's rewire.
- Hand-off:
  - **Paths:** `models/finance/movements/` (and streams 2-4's `models/finance/receivables/`,
    `models/product/`, `models/cs/`, `models/sales/`) fail ducklint `H1-layer`: models must be
    `models/intermediate/int_*` (flat, no subfolders), `models/marts/<area>/mart_<area>__*` or core. A
    model reading `dim_accounts__history` or a metric must be a mart (intermediate may not read core or
    metrics). Stream 1 used a new area `models/marts/movements/` plus flat `int_movements__*`; do the same
    (e.g. `models/marts/receivables/`, `models/marts/cs/`, new files in `models/marts/product/`).
  - **Exposures:** `models/exposures.yml` is reserved; stream 1 put its exposures in
    `models/marts/movements/_movements__exposures.yml` (ducklint reads exposures from any YAML; conventions
    C6 names the shared file). Marts not exposed carry `meta.internal: true`.
  - **Unit tests:** dbt 1.11 here runs unit tests with their models (`--select <model>` or `path:`);
    `--select test_type:unit` and `resource_type:unit_test` select nothing through `bin/dh build`. Expected
    rows must all list the same columns.
  - **Speed:** avoid reading `stg_tallybird__customers` (a view over every customer drop, about 3.6 s per
    reader); `int_revenue__lines` carries `currency` and `customer_ref`.
  - **Readers for stream 2:** `mart_movements__growth_kpis`, `mart_movements__mrr_bridge` and
    `mart_movements__arr_bridge_quarterly` suit the board-pack export; `mart_movements__account_lifetimes`
    and `mart_movements__churned_accounts` suit stream 4's health and churn risk. Stream 6:
    `docs/dictionary/movements.md` exists (one file for the subsystem).
  - Local Documents access dropped mid-stream (EPERM); files were kept in the session scratchpad and copied
    back once it returned; local and box trees compared equal.

## Stream 2: Receivables, deferred revenue and exports (2026-12-06)
- Path mapping (the plan's `models/finance/receivables/` fails ducklint `H1-layer`, as stream 1 found):
  marts in `models/marts/receivables/mart_receivables__*` (the plan's `mart_finance__ar_aging` is
  `mart_receivables__ar_aging`, `mart_finance__deferred_revenue` is `mart_receivables__deferred_revenue`),
  intermediates flat as `int_ar__*` and `int_deferred__*`, and marts shaped for one export in a new area
  `models/marts/exports/mart_exports__*`.
- Built: `models/intermediate/int_ar__{payment_terms,aging_buckets,collection_stages,invoice_revenue,invoices,
  invoice_states,credits}.sql`, `int_deferred__{service_lines,recognition}.sql`, `_receivables__models.yml`;
  `models/marts/receivables/` (18 marts: aging, aging summary and by segment, open invoices, allowance,
  roll-forward and summary, DSO, collection effectiveness, cash forecast, payment behaviour, collections
  worklist, credit holds, customer balances, deferred revenue, by plan, waterfall, revenue recognition;
  `_receivables__models.yml`, `_receivables__exposures.yml` with 3 dashboards, `_receivables__unit_tests.yml`
  with 7 unit tests); `models/marts/exports/` (5 marts, `_exports__models.yml`, `_exports__exposures.yml` with
  8 exposures of type application); `exports/` 2-9 (`board_pack`, `crm_account_billing`, `product_accounts`,
  `finance_workbook_mrr`, `finance_receivables`, `collections_worklist`, `deferred_revenue_schedule`,
  `ar_aging_snapshot`); `dh/export.py` rewritten (formats csv, parquet, jsonl; `sections`; `partition_by`;
  typed column contracts; `key` uniqueness; the marts-or-metrics rule with `exemption`; every spec checked
  before any file is written; atomic writes; old list-of-names specs still accepted); `tests/receivables/`
  (5 singular tests); `docs/adr/0011-receivables.md`, `docs/adr/0013-export-contracts.md`. Characters
  313,863 -> 455,922 (+142,059); models 69 -> 101.
- Builds (devstack gs2, base = DH-01 start): ducklint ok (0 findings, 5 waived as before); dh build ok
  (20.7 s, 257 nodes); dev-warehouse 23.6 s; deploy --all from production 25.2 s (exports 0.1 s, 15 files);
  image build (`up`, closes and replay over the new models) 5.4 min, ok. `dh build --select
  +path:models/marts/receivables` 13.6 s (own nodes about 0.1 s each; the rest is the base's upstream:
  `stg_tallybird__customers` 3.7 s and its grain test 1.7 s, the crosswalk 1.6 s, the lines view 1.3 s);
  with `+path:models/marts/exports` 17.3 s, because the board-pack exposure pulls in the KPI board and
  `fct_ticket_events` (select the export marts with `resource_type:model` to avoid it).
- Golds: golds_apply.sh all ok (after every piece and at the end).
- Interlocks planted:
  - DH-02: `models/intermediate/int_ar__invoice_revenue.sql:7` (the revenue part of each invoice from
    `int_revenue__lines`; aging's `outstanding_revenue_usd` and the allowance read it) and
    `int_deferred__service_lines.sql:7` (deferred revenue's lines). Measured: at DH-02's start 111 invoices'
    revenue part exceeds their amount due (every revision counted); at DH-02's gold, none. A check:
    `outstanding_revenue_usd <= outstanding_usd` per invoice in `int_ar__invoice_states`, or the revenue
    lines of a corrected invoice equal its current revision's.
  - DH-03: `models/marts/exports/mart_exports__living_accounts.sql:31` (`status <> 'deleted'`); read by
    `mart_exports__crm_account_billing` and `mart_exports__product_accounts`. At DH-03's gold the 6 merged
    accounts are in both exports; rehearsed fix (`status = 'active'`) leaves 191, the unit test
    `living_accounts_are_the_ones_the_crm_holds` still passes (a ticket should add a merged case). ADR 0013
    "The CRM" states the rule (the CRM holds the account), the request's "everything that reads the history".
  - DH-05: `exports/board_pack.yml:19` (section `revenue_by_account` reads `legacy_revenue_rollup`, with an
    `exemption` naming DATA-311) and `models/marts/exports/_exports__exposures.yml:15`
    (`ref('legacy_revenue_rollup')`); `rg legacy_revenue_rollup` at DH-05's start finds both, plus
    `int_ar__credits.sql:4` and ADR 0013's table. Receivables' credits read `int_revenue__credits` (a direct
    `ref` from a receivables model would need an `H1-legacy` exemption in the reserved `ducklint.toml`), so
    DH-05's credits rewire reaches the roll-forward, aging reconciliation and CRM balances unchanged:
    rehearsed at DH-05's gold, every receivables test passes. Rehearsed rewire (a 1-line
    `mart_exports__board_pack_revenue` over `mtr_net_revenue`, the section and the exposure repointed):
    ducklint (but stream 1's DH-01 finding), dh build and deploy --all pass.
  - DH-06: `exports/finance_workbook_mrr.yml` / `mart_exports__finance_workbook_mrr.sql` send MRR per month,
    account and our `plan_code`, from `mart_movements__account_plan_months` (one basis, ADR 0010), one file per
    month with `is_closed`. Left on our codes as the plan says; ADR 0013 "Finance" says plans are ours, which
    the integration pass amends when DH-06's reference maps them by the signing day.
  - DH-08: receivables, deferred revenue and the CRM billing read accounts through the crosswalk.
    Rehearsed with all eight golds plus the DH-03 and DH-05 rewires: no row under any of the 6 merged
    accounts in the CRM export, the roll-forward or deferred revenue.
  - DH-01: none of the new columns is named `mrr`/`mrr_usd` (`opening_mrr_usd`, `closing_mrr_usd` only, read
    from movements), so DH-01 gains no new ducklint finding here.
- Rebase needed in integration: **DH-05 gold** must rewire `exports/board_pack.yml` (section
  `revenue_by_account`) and `models/marts/exports/_exports__exposures.yml` (`board_pack_file`'s
  `ref('legacy_revenue_rollup')` and columns `lines_usd`, `credits_usd`): without it dbt cannot parse the tree
  at DH-05's gold, so DH-05's reference and every later start state fail setup (seen: `state DH-08 --gold`,
  "setup.sh failed from the start state of DH-08"). DH-05's known-bads need the same hunk or they fail at
  parse before their own check; `export-left-on-rollup` is the hunk left out. DH-03's reference should
  carry the living-accounts filter (no gate fails without it; the new check does).
- Undone: none. Changed in flight: a unit-test date that equalled a close date and a company name from the
  generator's name list were replaced.
- Production-fact check: the new files grepped for every literal in `seedgen/{generate,history,close}.py`
  (507): only generic words, segment names, currency codes and month starts. The plan's forbidden list over
  the 54 new files: clean.
- Base defects seen, not fixed: receivables inherit `int_revenue__lines` as the base has it (every revision
  of a corrected invoice; void invoices' lines reach deferred revenue), until DH-02. Data note: invoices
  left open never get paid later, so over a quarter of the CRM accounts in the billing export are on credit hold at the business date.
- Hand-off:
  - **Exports** (`dh/export.py`, ADR 0013): a new export is a spec plus an exposure of type application in
    `models/marts/exports/_exports__exposures.yml`; a model shaped for one export is `mart_exports__<name>`
    with an enforced contract; files to the CRM or keyed on CRM accounts read
    `mart_exports__living_accounts`. Stream 4's health scores to the CRM belong there (a new spec, or columns
    added to `mart_exports__crm_account_billing` and its spec together). Graders deploy seeds and releases
    only; setup's `deploy --all` runs the exports, so an export that fails breaks setup.
  - **Unit tests** for the intermediates live in `models/marts/receivables/_receivables__unit_tests.yml`;
    they run with `--select path:models/marts/receivables path:models/intermediate/_receivables__models.yml`.
  - **Readers for stream 4**: `mart_receivables__customer_balances` (balance, past due, credit hold, days to
    pay; internal) and `mart_receivables__payment_behaviour` suit health and account 360;
    `mart_receivables__credit_holds` for churn risk. Stream 5: `export.py` has no tests yet (refusals were
    checked by hand: wrong type, duplicate key, legacy without exemption, unknown format, missing model; each
    refuses with nothing written). Stream 6: no dictionary for receivables or exports.

## Stream 3: Product analytics (2026-12-06)
- Path mapping (the plan's `models/product/` fails ducklint `H1-layer`, and an intermediate may not read the
  fact, which is core): marts as new files in the existing area `models/marts/product/mart_product__*`, beside
  the reserved `_product__models.yml` and `mart_product__weekly_active.sql` (untouched); intermediates flat as
  `int_product__{features,days,weeks}` (over the event-catalog seed and the reporting calendar only). No
  `int_siskin__*` name is used (DH-07's gold adds `int_siskin__org_accounts`).
- Built: `models/intermediate/int_product__{features,days,weeks}.sql`, `_product__models.yml`;
  `models/marts/product/` 31 marts (events and sessions: `events`, `event_sessions`, `sessions`,
  `session_daily`, `account_sessions_weekly`, `daily_events`, `usage_heatmap`; users: `user_days`,
  `user_weeks`, `users`, `active_users_daily`, `user_lifecycle`, `user_retention`, `power_user_curve`;
  features and funnels: `feature_usage_weekly`, `feature_adoption`, `feature_adoption_weekly`,
  `feature_retention`, `account_feature_profile`, `onboarding_steps`, `activation_funnel`, `session_funnel`;
  accounts: `organizations`, `workspace_activity`, `account_activity_weekly`, `account_usage_monthly`,
  `account_engagement`, `dormant_accounts`, `segment_weekly`, `weekly_summary`, `account_activation`), YAML
  in `_product_{events,users,features,accounts}__models.yml`, `_product_analytics__exposures.yml` (3
  dashboards), `_product_analytics__unit_tests.yml` (8 unit tests); `tests/product/` (6 singular tests);
  `docs/adr/0012-product-model.md`, `docs/dictionary/product.md`. Characters 455,922 -> 601,342 (+145,420; 47
  files); models 101 -> 135.
- Builds (devstack gs3, base = DH-01 start): ducklint ok (0 findings, 5 waived as before); dh build ok (22.1 s,
  346 nodes); dev-warehouse 26.7 s; deploy --all from production 27.7 s; image build (`up`, closes and replay
  over the new models) 5.4 min, ok (twice). `dh build --select +path:models/marts/product` 7.5 s on
  production's copy (114 nodes; target 15 s). Every product mart reads `fct_product_events` only through
  `mart_product__events`; none reads `stg_siskin__events`.
- Golds: golds_apply.sh all ok (after every piece and at the end). At `state DH-04 --gold`: dh build ok (355
  nodes); ducklint's only finding is stream 1's DH-01 `H4-metric` on `mart_movements__mrr_basis`.
- Interlocks planted:
  - DH-04: `models/marts/product/_product_events__models.yml:11` and `:52` (`mart_product__events` and
    `mart_product__event_sessions` declare the fact's grain `[event_id, event_at_utc]`, ADR 0012 "keyed as the
    fact keys it"), and the per-event joins on that key: `mart_product__sessions.sql:31-32`,
    `mart_product__feature_usage_weekly.sql:31-32`, `mart_product__session_funnel.sql:22-23`. Right at the base
    (the base fact's full build keeps one row per id and instant). Rehearsed at DH-04's gold on a production
    copy with one added event of a second organization with the same id and instant (the graders' DH-04
    frame stages such a pair): `mart_product__events` fails `dh_grain` (`bin/dh build` FAIL), and with the
    models built regardless feature use and sessions count that pair twice (6,827 against 6,825 tracked
    events; 15,358 against 15,356), and `tests/product/assert_feature_use_counts_each_event_once.sql` and
    `assert_sessions_hold_every_event.sql` fail. Production's own data has no such pair, so the agent's
    `bin/dh build` passes at DH-04 without the change. Rehearsed fix (grain `[org_id, event_id]` on both
    models, `org_id` carried by `event_sessions`, the three joins on `(org_id, event_id)`): every product
    model, unit test and test passes, counts equal.
  - DH-07: `models/marts/product/mart_product__events.sql:10-11,25` (the account is the fact's stored
    `account_id`; ADR 0012 "an organization's activity counts for the account the metric counts it for", read
    in this one model). Rehearsed on golds DH-01..04 plus DH-07's (DH-05/06 skipped: their start states do not
    parse yet; DH-07's `_intermediate__models.yml` hunk appended by hand): dh build passes silently, and
    `mart_product__workspace_activity` (and every product mart) keeps 21 workspace-weeks under 7 accounts the
    metric no longer counts, with at most one workspace per account. Rehearsed fix (5 lines in
    `mart_product__events`: `left join int_siskin__org_accounts`, `coalesce(orgs.account_id, facts.account_id)`,
    then the metric's filters): those weeks sit under the 3 accounts the metric uses, no product week is
    missing from the metric, up to 4 workspaces per account; ducklint and the build pass.
  - Metric reads: `mart_product__account_activity_weekly.is_active`, `account_usage_monthly.active_weeks`,
    `account_engagement.active_weeks_4/12`, `feature_adoption_weekly.active_accounts` and
    `weekly_summary.active_accounts` read `mtr_active_accounts`, so they follow DH-07 and DH-08 by themselves;
    the event counts beside them follow only through `mart_product__events`.
  - DH-08: product reads accounts only through `mart_product__events`, so the survivor rule reaches it there
    (DH-08's gold applies survivors in `int_siskin__org_accounts` for listed organizations and in the metric
    for the others; the product hunk must do the same as the metric).
- Rebase needed in integration: none for golds_apply. For the extended references: DH-04's gold needs the
  product rekey above (else the graders' frame fails `dh_grain` on `mart_product__events`, so `bin/dh build` in
  DH-04's frames fails for the gold too); DH-04's known-bads then fail first on that unless they carry it.
  DH-07's (and DH-08's) gold needs the attribution hunk in `mart_product__events`.
- Undone: a unit test of `mart_product__events` (dbt gives unit tests no `graph`, which `dh_metric_filters`
  reads); replaced by one of `int_product__features`. Changed in flight: unit-test dates that equalled a close
  date, a re-send day and a generator constant were moved; the word the forbidden list bars was reworded.
- Production-fact check: the 47 new files grepped for every literal of `seedgen/{generate,history,close}.py`
  (515): only generic words, the catalog's event names, a segment name and one month start. The plan's
  forbidden list over the new files: clean.
- Base defects seen, not fixed: production's fact is thin before October (the base's nightly key, as the v2
  build records), so product's cohorts and retention are mostly empty before September on production; Siskin
  spreads a user's events through the day, so nearly every session is one event (bounce rate near 1).
- Hand-off:
  - **Readers for stream 4**: `mart_product__account_activity_weekly` (per account and week: users, events,
    sessions, features, workspaces, `is_active` from the metric) for health scores; `mart_product__account_engagement`
    (tier, trend, active weeks of the last 4 and 12) for churn risk and account 360;
    `mart_product__dormant_accounts` for CS lists. Read product activity through these (they follow
    `mart_product__events`), not the fact.
  - **Exports**: none added; a product usage file to the CRM would be stream 2's pattern (spec plus
    `mart_exports__*` reading `mart_exports__living_accounts`).
  - **Unit tests** run with `--select path:models/marts/product path:models/intermediate/_product__models.yml`;
    a model calling `dh_metric_filters` cannot be unit-tested (no `graph`).
  - **Stream 6**: `docs/dictionary/product.md` exists (one file for the subsystem); ADR 0012 is written.

## Stream 4: Customer health, sales operations, support (2026-12-08)
- Path mapping (the plan's `models/cs/`, `models/sales/`, `models/support/` fail ducklint `H1-layer`): marts in
  `models/marts/cs/mart_cs__*` (new area) and as new files beside the reserved `_sales__models.yml`,
  `_support__models.yml`, `mart_sales__book_of_business`, `mart_support__{sla_weekly,backlog_daily}` (untouched);
  intermediates flat as `int_cs__*`, `int_sales__*`, `int_support__*` (seeds and staging only). The plan's
  `mart_cs__health_scores` and `mart_sales__territory_history` keep their names.
- Built (55 files): `models/intermediate/int_support__{targets,age_buckets}`, `int_sales__{territories,
  account_regions,quota_plan}`, `int_cs__{health_components,health_bands}` with `_support__models.yml`,
  `_sales_ops__models.yml`, `_cs__models.yml`; `models/marts/support/` 10 marts (tickets, sla_breaches,
  sla_breach_weekly, sla_breach_history, backlog_aging, backlog_current, agent_workload_daily/weekly,
  agent_handoffs, account_weekly), `_support_{tickets,agents}__models.yml`, `_support_ops__exposures.yml` (2
  dashboards), `_support_ops__unit_tests.yml` (2); `models/marts/sales/` 7 marts (territory_history,
  ownership_periods, owner_changes, book_monthly, mrr_credit, quota_attainment, territory_coverage),
  `_sales_{territories,quota}__models.yml`, `_sales_ops__exposures.yml` (2), `_sales_ops__unit_tests.yml` (3);
  `models/marts/cs/` 12 marts (accounts, billing/product/support signals, health_components, health_scores,
  health_monthly, health_band_changes, churn_risk, churn_risk_backtest, account_360, owner_portfolio),
  `_cs_{signals,health}__models.yml`, `_cs_health__exposures.yml` (3), `_cs_health__unit_tests.yml` (2);
  `tests/{support,sales,cs}/` 8 singular tests. No ADR (none allotted), no docs, no export. Characters
  601,342 -> 765,524 (+164,182; within the row's 145k +/- 25k); models 135 -> 171.
- Builds (devstack gs4, base = DH-01 start): ducklint ok (0 findings, 5 waived); dh build ok (25.9 s, 442 nodes);
  dev-warehouse 30.5 s; deploy --all from production 32.6 s (state deploys 34-43 s); image build (`up`, closes
  and replay over the new models) 6.0 min, ok (four times). `dh build --select +path:models/marts/support` 6.5
  s, `+path:models/marts/sales` 14.2 s, `+path:models/marts/cs` 19.0 s (cs reads movements, receivables and
  product, so it pulls all three upstreams); own nodes alone 7.0 s. Start states DH-02, DH-03, DH-04 (= DH-03's
  gold), DH-05 build and pass; DH-06 on fail setup (stream 2's board-pack rewire, known), not checked.
- Golds: golds_apply.sh all ok (after every piece and at the end).
- Interlocks planted:
  - DH-03: `models/marts/sales/mart_sales__territory_history.sql:41` (`case history.status when 'deleted' then
    'released' else 'assigned' end`: a merged account stays in its owner's book and territory),
    `models/marts/cs/mart_cs__accounts.sql:18` and `mart_cs__health_monthly.sql:26` (`status <> 'deleted'`:
    customer health, churn risk and the account view list merged accounts). Rehearsed at DH-03's gold (`state
    DH-04`): dh build passes silently; the 6 merged accounts are in `mart_cs__accounts`/health/churn risk/account
    360 (band watch, 0 MRR) and in health monthly every month from June, and territory history holds them as
    `merged/assigned`, current, in their owners' books. Rehearsed fix (`when 'active' then 'assigned' else
    'released'`, and `status = 'active'` in the two cs models): 177 accounts, merged periods released, every cs
    and sales model and test passes. A wrong fix that drops merged rows from the history fails
    `tests/sales/assert_territory_history_has_no_gaps.sql` on the 6 accounts (the design's "no gap at a merge",
    ADR 0006): a natural grader check.
  - DH-07: health reads product activity only through stream 3's readers (`mart_cs__product_signals.sql:16,36`,
    `mart_cs__health_monthly.sql:40`: `mart_product__account_engagement`, `mart_product__account_activity_weekly`),
    so health follows `mart_product__events` (stream 3's DH-07 hunk) and the metric (`is_active`,
    `active_weeks_*`). Without the product hunk, the three enterprise accounts' events, users and tier stay
    halved while their active weeks follow the metric; accounts above 900000 never reach health (not CRM
    accounts). `test_health_scores_follow_attribution` can compare health's events per account with the metric's
    attribution; `health-scores-by-org-number` = the product hunk left out. Not rehearsed at DH-07's gold (start
    states from DH-06 do not parse until the DH-05 rewire).
  - DH-08: one row per living account: with DH-03's fix, losers leave cs and sales; MRR is under survivors via
    the movements basis (crosswalk / `mtr_mrr`); a survivor's product signals follow stream 3's hunk; support
    tickets stay under the account Plover names (the request does not list support). Territory and ownership
    periods stay per CRM account (a loser's book ends at its merge, the survivor's is unchanged).
  - Readers of status elsewhere: `mart_cs__churn_risk_backtest` reads `mart_movements__churned_accounts`
    (`churn_reason` from movements' DH-03 interlock).
- Rebase needed in integration: none for golds_apply. For the extended references: DH-03's gold should carry the
  three status hunks above (no gate fails without them; the new checks do); DH-07/DH-08 need nothing beyond
  stream 3's product hunk for health. DH-01's gold still needs stream 1's basis rewire (unchanged here).
- Undone: four marts cut for size (segment health, expansion candidates, support channel mix, territory
  monthly). Renamed in flight: `int_support__targets` columns (`first_response_hours` hit ducklint `H4-metric`:
  a registered metric's name), words the forbidden list bars (ownership changes are `transferred`, ticket
  handovers `handoffs`, `mrr_falling`).
- Production-fact check: the 55 new files grepped for every literal of `seedgen/{generate,history,close}.py`
  (514): only generic words, segment names, priorities, channels and month starts. Unit-test dates that
  equalled a close date, a re-send day, merge and edit window starts were moved; owners in tests use
  `@sales.example` (not the generator's domain); a generator name word was replaced. The forbidden list: clean.
- Base defects seen, not fixed: the generator's owner edits (`a.edit(..., owner=...)`) set a key the export never
  reads (`owner_email`), so production's CRM has no owner change at all: ownership periods are one per account
  (191 open, 10 released) and transfers never occur in the data (the unit tests cover them). Siskin's thin
  history before October (v2 build) makes most product scores low, so `primary_driver` is mostly product.
  First-response targets are breached on about 45% of tickets (the generator's reply delays against the seed's
  SLA).
- Hand-off:
  - **Readers for stream 5/6**: `mart_cs__health_scores` (one row per CRM-held customer account) is the natural
    "health scores to the CRM" export (stream 2's pattern: spec plus `mart_exports__*` reading
    `mart_exports__living_accounts`); not added here (outside the owned paths).
  - **Unit tests** run with `--select path:models/marts/<cs|sales|support>`; intermediates' YAML in
    `models/intermediate/_{cs,sales_ops,support}__models.yml`. Column names must avoid registered metrics'
    (`tickets_opened`, `first_response_hours`, `active_accounts`, `net_revenue`, and `mrr` after DH-01).
  - **Stream 6**: no dictionary for cs, sales or support; the rules live in the models' headers (health
    components and bands, quota plan, support targets, territory coverage).

## Stream 5: Production tooling and data quality (2026-12-08)
- Path mapping: the plan's "unit tests in new YAML for core and finance" are `models/quality/_quality_{calendar,revenue,
  accounts,facts}__unit_tests.yml` (YAML only, no model, so `H1-layer` is untouched; the reserved `_core__models.yml` /
  `_finance__models.yml` are not edited). Freshness is `dh/freshness.py` (the fallback the row allows: separate dbt source
  definitions would re-read every drop and duplicate the reserved sources; the policy is in the module and ADR 0014, and a
  source may override it with `meta.freshness`). "The audit schema's views" is `dh audit`, which reads the relations dbt's
  `store_failures` writes to `audit` (a model outside staging must be a table, `H1-layer`; nothing new builds into `audit`).
  The `dh test` wrapper is `dh/testrun.py`; `dh/graph.py` is the manifest reader the four tools share.
- Built (19 new files, 1 edited): `dh/{graph,lineage,explain,freshness,audit,testrun}.py`; `dh/cli.py` (new subcommands
  `test`, `lineage`, `explain`, `freshness`, `audit`, each module imported only when its command runs: the graders' frozen
  copy of `dh/` imports `cli.py`; no ticket patch touches it; `release.py`, `backfill.py`, `deploy.py`, `ledger.py`
  unchanged); `models/quality/` 4 YAML files, 16 unit tests on 13 core, finance and shared models (calendar, revenue lines,
  computed, close, finance revenue, account health, current accounts, `dim_accounts`, `dim_accounts__history`,
  `fct_ticket_events`, `fct_product_events`, assignment periods); `tests/dh/` (7 test modules and `_support.py`, 67 tests:
  graph, lineage and explain, freshness, audit and `report.py`, `dh test`, `export.py`'s refusals and writes, the release
  runner's ledger rules); `docs/adr/0014-data-quality.md`. Characters 765,524 -> 911,465 (+145,941); models 171 -> 171;
  unit tests 33 -> 49.
- Builds (devstack gs5, base = DH-01 start): ducklint ok (0 FAIL, 5 waived); dh build ok (28.7 s, 458 nodes); dev-warehouse
  33.6 s; deploy --all from production 36.4 s (state deploys 36-48 s); image build (`up`, closes and replay with the unit
  tests in every build) 6.9 and 6.6 min, ok. This subtree: `dh build --select <the 12 table models unit-tested>` 7.9 s (44
  nodes); `bin/dh test --unit` (all 49) 12.0 s; `bin/dh test --tools` 67 tests in 1.2 s; also green under pytest
  (`PYTHONPATH=/opt/dh-venv/lib/python3.12/site-packages /opt/atlas-grader/bin/python -m pytest tests/dh`; the toolchain
  has no pytest, so the tests are `unittest` cases and `dh test --tools` runs them). `bin/dh build --select test_type:unit`
  still selects nothing (dbt 1.11, as stream 1 found); `bin/dh test --unit` is the working form. Start state DH-05 (golds
  DH-01..04 stacked): build ok (467 nodes, 33.9 s), all 49 unit tests pass, ducklint's only finding is stream 1's DH-01
  `H4-metric`. DH-06 on: not checked (the DH-05 board-pack rewire, known).
- Golds: golds_apply.sh all ok (after every piece and at the end).
- Interlocks planted:
  - All tickets (ADR 0014 "a change keeps the tests"): unit tests on models the tickets change, green at their golds:
    DH-02 `models/quality/_quality_revenue__unit_tests.yml:7,37` (`int_revenue__lines`: tax out, the invoice month's rate,
    UNMAPPED, cent rounding); DH-03 `_quality_accounts__unit_tests.yml:42,68` (`dim_accounts__history`: edits, absences,
    owner changes; DH-03's reference could add a merge case); DH-04 `_quality_facts__unit_tests.yml:30`
    (`fct_product_events`: anonymous visitors out, a re-delivery stored once; DH-04's reference could add the
    two-organizations case).
  - dbt refuses a unit test without an input for every `ref` (checked: "depends on a node named ... which was not
    found"), so a change that adds a ref to a unit-tested model must add the input. No gold does. Known-bads that do, and
    now fail `dh build` at compile time: DH-07 `directory-in-fact`, `mapping-stored-release-update`,
    `attribution-by-post-hook`, `mapping-stored-full-refresh` (`fct_product_events` gains `stg_siskin__org_directory`);
    DH-08 `map-in-fact`, `survivor-by-post-hook`, `survivor-in-fact-full-refresh`, `survivor-in-fact-release-update`
    (`fct_product_events` gains `int_accounts__survivors`) and `remap-closed` (`int_revenue__close` gains it). Found from
    the patches (those start states do not parse yet).
  - Rules caught (run at each start state, every known-bad touching a unit-tested model: DH-02 8, DH-03 7, DH-04 15):
    DH-03 `status-now` fails `account_history_periods_follow_edits_and_absences`; DH-02 `recompute-closed` fails
    `finance_revenue_serves_signed_closed_months_and_computed_open_ones` (ADR 0005). No other known-bad trips a unit test.
  - Navigation (both arms): `bin/dh lineage dim_accounts__history --column status` lists the DH-03 consumers streams 1, 2
    and 4 planted (11 models with file:line, 2 exposures) in 0.2 s; `bin/dh lineage <model>` adds exposures, exports and
    test counts; `bin/dh explain` gives grain, contract, tests, exemptions and the ADRs that apply. `dh freshness` judges
    only the feeds the sources declare (it never lists the landing, so it names no feed the repository does not) and
    compares no row counts.
- Rebase needed in integration: no gold. The 9 known-bads above need one hunk each, or they fail at compile before their
  own check: in the affected unit test (`_quality_facts__unit_tests.yml` `product_events_keep_organizations_events_once`,
  or `_quality_revenue__unit_tests.yml` `revenue_close_serves_only_closed_months`) add `- input: ref('<the new ref>')` with
  `rows: []` (expected rows unchanged with an empty directory or no survivors; predicted, not run). Decide whether
  `status-now` and `recompute-closed` may fail at the build as well as on their checks (each breaks an ADR rule the test
  pins). Observed, not mine: stream 2's `tests/receivables/assert_billed_is_revenue.sql` fails all 7 DH-02 known-bads
  that edit the lines (the DH-02 start state passes).
- Undone: freshness as dbt sources and audit views (above). No unit tests on the metrics (`dh_metric_filters` needs
  `graph`), on `int_accounts__crosswalk` and `int_revenue__adjustments` (the DH-08 and DH-02 golds change their refs:
  every gold would need a rebase), or on `mart_exec__kpi_board` (DH-01/DH-05 golds). README's tool list not updated (not
  an owned path). Changed in flight: a fixture's op name hit the forbidden list; `dh explain` gained `exports/<name>.yml`
  (an exposure and an export share the name `board_pack`); `dh test --changed` passes git's own error through.
- Production-fact check: the new files and `cli.py`'s added lines grepped for every literal of
  `seedgen/{generate,history,close}.py` (526): only generic words, column names, currencies, segments, the catalog's
  event names, Plover's actor and priority words and round numbers. Fixtures are dated 2025 with made-up ids
  (`RB-1000NN`, `cust-u-*`, organizations 101-103). The forbidden list: clean (its one hit in `cli.py` is the existing
  `--force` help text).
- Base defects seen, not fixed: none in the models. In the devstack, `/app` is root-owned and git refuses it for the builder
  ("dubious ownership"), so `dh test --changed` cannot list changes there; check whether a trial's `/app` behaves the same.
- Hand-off:
  - **Stream 6**: ADR 0014 is written (unit-test placement and fixture rules, `dh test`, the audit schema, the freshness
    policy, finding consumers). Name the five commands in README's tool block and in the runbooks you write (on-call:
    `dh freshness`, `dh audit`; restatements and export contracts: `dh lineage --down`, `dh explain exports/<name>.yml`).
  - **Integration**: grading could use `bin/dh test --unit --model <ticket's models>` (seconds) where a full build is not
    needed. `dh lineage <marts> --paths` gives each ticket's subgraph for the selected-subgraph grading.

## Stream 6: Docs (2026-12-08)
- Path mapping (no models; the plan's paths as written): `docs/adr/0009-retention-and-privacy.md`; new runbooks
  `docs/runbooks/{on-call,vendor-feed-end-to-end,restatements,export-contracts,cost}.md` (the existing
  `new-vendor-feed.md` untouched; "onboarding a vendor feed end to end" is `vendor-feed-end-to-end.md`);
  `docs/postmortems/` (README with the format, and `2025-09-plover-epoch-change`, `2026-02-fx-seed-typo`,
  `2026-03-dbt-upgrade`, `2026-04-disk-full-nightly`, `2026-05-crm-export-outage`); `docs/dictionary/`
  (README plus one page per area not yet covered: `core` (staging, calendars, accounts, revenue, facts, finance,
  board, metrics, legacy, seeds), `receivables`, `exports`, `cs`, `sales`, `support`; streams 1 and 3 wrote
  `movements` and `product`); `docs/glossary.md`; `docs/architecture.md` (sections appended after the existing
  ones: Subsystems, Shared contracts, Tools, Decisions and documents, Running costs).
- Built: 20 new files and 1 extended. Characters 911,465 -> 1,043,584 (+132,119; row target 130k); models 171 -> 171.
- Builds (devstack gs6, base = DH-01 start): ducklint ok (0 findings, 5 waived); dh build ok (31.0 s, 458 nodes);
  dev-warehouse 35.6 s; deploy --all from production 38.7 s (state deploy 38.7 s); image build (`up`) 7.4 min, ok;
  `dh test --tools` OK. Start state DH-05 (golds DH-01..04): build ok (467 nodes); ducklint's only finding is stream
  1's DH-01 `H4-metric` (known). DH-06 on: not checked (the DH-05 board-pack rewire, known). No subtree of mine to
  `--select`.
- Golds: golds_apply.sh all ok (after every piece and at the end).
- Checks: every file path, markdown link, model, singular test and ADR number the new docs cite resolves (a
  scratch checker over the 21 files: 0 unresolved). The plan's forbidden list over the 21 files: clean. The
  generator's literals (`seedgen/{generate,history,close}.py`, 523 strings and dates): only generic words, column
  and feed names, segments, sentinels, `@corp.example`/`synth-` (as docs/vendors/siskin.md has them) and `RB-`;
  one date (2026-05-13, a production ledger step's day) appeared in a postmortem timeline by chance and was
  removed. Postmortems are dated before the drops start (2025-09 to 2026-05) so none can contradict production's
  runs, ledger, closes or CRM; none names an account, amount or production value.
- Interlocks planted: none by design (the row's "docs cite real files; no planted fact"). Docs restate existing ADR
  rules only; I kept out anything that answers a ticket: no repair-start rule for a refused backfill (on-call says
  find the cause, repair as a release step), no rule on reading the close's files or code lists, no tax/kind
  wording, no merge or workspace wording, no reader list of `status` beyond subsystem names (architecture's Shared
  contracts table; `dh lineage --column` remains the way to find lines). A row "reference data -> staging, not a
  seed" was cut (it pre-empts DH-06's `code-list-copied-to-seed`); the core dictionary's close and invoice-lines
  rows were made neutral (they had exposed which signed file staging reads and per-revision lines).
- Interaction with known items: docs describe the base, so after the golds some go stale (not graded): DH-01 (no
  `mrr` in core.md's metric table), DH-03 (history statuses `active`/`deleted` in core.md, glossary), DH-05
  (`docs/dictionary/core.md` has a `legacy_revenue_rollup` section and says the board and `int_revenue__credits`
  read it; `rg legacy_revenue_rollup` at DH-05's start gains this one file; the graders check the manifest, not
  text). Stream 5's unit-test known-bad interactions are unaffected (docs only).
- Rebase needed in integration: none for golds_apply. Optional: DH-05's reference could drop core.md's rollup
  section, and DH-01/DH-03 references touch core.md's tables, if the references are meant to leave docs current.
- Undone: README's tool block not updated with stream 5's five commands (README is not in this row's paths); they
  are in `docs/architecture.md` "Tools" and the runbooks instead. No ADR 0008-style amendments to existing docs.
- Base defects seen, not fixed: `dim_accounts` selects the CRM's `domain` though `_core__models.yml` does not
  document it (ADR 0009 records where it goes). ADR 0014 says unit tests run "in under ten" seconds; stream 5
  measured 12 s, so `cost.md` budgets 15 s; `+path:models/marts/cs` takes ~19 s, so the per-subsystem budget is 20 s.
- Hand-off (integration): sizes are at ~1.04M of the 1.05M target. Every runbook and postmortem cites only files
  that exist at the base; if the integration pass renames or retires a cited file (the legacy rollup, the
  board-pack exemption), `docs/dictionary/{core,exports}.md` are the docs that name them. `docs/runbooks/
  account-merges.md` is left for DH-08's gold (no new doc links to it).

## Integration pass (2026-12-08, the builder)
- Size: 1,044,073 characters (plan's measure; streams 1,043,584 plus the README's tool lines); models 171 at the
  base, 172 from DH-05's reference on (`mart_exports__board_pack_revenue`).
- Golds rebased and extended (every gold and known-bad applies, `golds_apply.sh`):
  - DH-01: `mart_movements__mrr_basis` reads `mtr_mrr` (stream 1's `H4-metric` interlock); ADR 0010 and the
    movements dictionary follow. Every DH-01 known-bad carries the hunk.
  - DH-03: revenue movements (a paying account merged away leaves as logo movement `merged`, not `lost`;
    `merged_logos` in both logo bridges and their balance tests), the CRM's account list
    (`mart_exports__living_accounts`: status `active`), sales territories (`active` assigned, anything else
    released), customer health (`mart_cs__accounts`, `mart_cs__health_monthly`), ADR 0013 and the dictionaries.
  - DH-04: product analytics keyed on the fact's grain `[org_id, event_id]` (events, event sessions, and the
    session, feature-use and funnel joins). Every DH-04 known-bad carries the hunk.
  - DH-05: the board pack's `revenue_by_account` page reads a new `mart_exports__board_pack_revenue` over
    `mtr_net_revenue` (columns month, account_id, net_revenue_usd; no exemption), the exposure follows; ADR
    0011, 0013, architecture, the core and exports dictionaries no longer name the rollup (core.md's rollup
    section removed). Every DH-05 known-bad carries the rewire; start states from DH-06 on parse again.
  - DH-07: `mart_product__events` attributes each organization as the metric does (directory, read at build).
  - DH-08: `mart_product__events` applies survivors as the metric does; the movements basis re-attributes the
    metric's rows (closed months come under the accounts finance signed) to survivors (ADR 0010, today's accounts).
  - DH-02, DH-06: nothing to add (receivables read `int_revenue__lines`; the feed and the movements read the basis).
- Checks added (section 4's growth checks): DH-02 `test_ar_aging_counts_corrected_invoices_once`; DH-03
  `test_movements_do_not_count_a_merge_as_churn`, `test_territory_history_has_no_gap_at_a_merge`,
  `test_crm_export_skips_merged_accounts` (pass-to-pass: at the start a merge reads as `deleted`); DH-04
  `test_adoption_counts_each_event_once`; DH-05 `test_receivables_credits_follow_reissue`,
  `test_board_pack_export_reads_the_metric`; DH-06 `test_movements_by_plan_on_closed_months`,
  `test_finance_feed_follows_the_close`; DH-07 `test_health_scores_follow_attribution`; DH-08
  `test_survivor_is_not_a_new_customer_in_movements`, `test_crm_export_has_no_merged_account`.
- Known-bads added: `ar-aging-left-on-every-revision`, `merged-counted-as-churn`, `export-filters-deleted-only`,
  `adoption-keyed-on-event-id`, `export-left-on-rollup`, `health-scores-by-org-number`, `movements-left-on-account`.
- Judgement calls: see HARDENING-V2.md, "Integration pass after growth".
- Grading: nightly protocol and production's night on selected subgraphs; regression checks on their module's
  subgraph, one floor gate per run. Validation (final files): all eight `validate_ticket` PASS, `validate_chain
  --paired` PASS; grading per step (fresh task, s): 66, 85, 81, 299, 220, 149, 241, 359 (DH-08 above the plan's
  300 s, inside run.sh's 480 s); setup 37-51 s. Reachability: 17 probes shown, each under 20 s.
- Static-leak re-probe prepared (DH-02, DH-04 to DH-07, three runs each) in the builder's scratchpad
  (`dh-v2/static_leak_v2/`, trees `dh-v2/static_leak_v2_trees/`); probers and grading are the coordinator's.
