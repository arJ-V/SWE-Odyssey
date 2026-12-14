# Data dictionary: product analytics

The product models of `models/marts/product/` (all but `mart_product__weekly_active`, which is the metric's
page) and the three `int_product__*` models of `models/intermediate/`: what each row is, what it reads, and who
reads it. The rules are ADR 0012; the column descriptions are in `models/marts/product/_product_*__models.yml`
and `models/intermediate/_product__models.yml`. Instants are naive UTC, weeks are the Monday of the ISO week,
months the first day of the UTC month (conventions C2); trailing windows end at the business date
(conventions C4).

Lineage, from the bottom:

```
siskin_event_catalog -> int_product__features
int_calendar__months + int_calendar__business_date -> int_product__days -> int_product__weeks
                                                       |
fct_product_events + int_product__features + the metric's filters -> mart_product__events  (the only reader of the fact)
                                                       |
events -> event_sessions -> sessions -> session_daily, account_sessions_weekly, session_funnel
events -> user_days -> user_weeks -> users, lifecycle, retention, power-user curve, active users
events + event_sessions -> feature_usage_weekly -> feature adoption, adoption page, feature retention
events -> onboarding_steps -> activation_funnel
events -> organizations, workspace_activity, daily_events, usage_heatmap, account_activation, feature profile
user weeks, sessions, feature use, workspaces + mtr_active_accounts -> account_activity_weekly
                                                       |
account weeks + mtr_active_accounts -> engagement -> dormant accounts; usage monthly; segments; weekly summary
```

To list a model's readers: `rg "ref\('mart_product__events'\)" models tests`, or the manifest after a build
(`.dh/target/manifest.json`, `child_map`). Every product model builds with
`bin/dh build --select +path:models/marts/product`.

## Intermediate

### int_product__features

One row per event of Siskin's catalog (`event_name`): its `feature` (navigation, dashboards, queries, reports,
sharing, exports, invitations, alerts, settings, monitoring; `other` until mapped), `feature_area` (navigation,
consume, build, collaborate, administer, system), `is_qualifying` (the catalog's `qualifies`),
`is_tracked_feature` (adoption follows it), and its `onboarding_step` (2 to 6) and `session_step` (2 to 4).
Read by `mart_product__events` and the adoption page.

### int_product__days

One row per reporting day (`day`), from the first reporting month to the business date: `week_start`,
`month`, `iso_weekday`, `is_weekend`, `days_before_business_date` (0 on the business date). Every trailing
window is counted on it.

### int_product__weeks

One row per ISO week of the reporting days (`week_start`): `week_end`, `month`, `days_reported`,
`is_complete` (all seven days are reporting days; false for the business date's week until its Sunday),
`week_index`, `previous_week_start`.

## Events and sessions

### mart_product__events (internal)

One row per event of the product fact, keyed as the fact keys an event, for the users the metric
`active_accounts` counts (its registry filters, through `dh_metric_filters`). Carries `org_id`, the
`account_id` the event counts for, `user_id`, `event_name`, its `feature`, `feature_area`, `is_qualifying`,
`is_tracked_feature`, both funnel steps, and `event_day`, `week_start`, `month`. Every product mart reads
events from here; it is the one place that decides which events and which account.

### mart_product__event_sessions (internal)

One row per event (the same key): its `session_id` (`<org_id>:<user_id>:<n>`), `session_number`,
`event_seq` within the session, `is_session_start`, and `seconds_since_previous`. A gap of 30 minutes or more
starts a session. Read by the sessions, feature use and the session funnel, each joined on the event's key.

### mart_product__sessions (internal)

One row per session: `account_id`, `org_id`, `user_id`, `started_at_utc`, `ended_at_utc`,
`duration_seconds` (first event to last), `events`, `qualifying_events`, `features_used`, `entry_event`,
`exit_event`, `is_bounce` (one event), `is_qualifying_session`, `session_day`, `week_start`.

### mart_product__session_daily (product engagement)

One row per reporting day: `sessions`, `users`, `sessions_per_user`, `median_duration_seconds`,
`average_duration_seconds`, `average_events_per_session`, `bounce_rate`, `qualifying_session_rate`. Days
without a session show zeros and empty averages.

### mart_product__account_sessions_weekly (internal)

One row per week and account with a session: `sessions`, `users_with_sessions`, `session_minutes`,
`median_session_seconds`, `bounced_sessions`, `qualifying_sessions`, `bounce_rate`. Read by
`mart_product__account_activity_weekly`.

### mart_product__daily_events (product engagement)

One row per reporting day and feature with events: `events`, `qualifying_events`, `users`, `accounts`. The
release-watch chart.

### mart_product__usage_heatmap (product engagement)

One row per ISO weekday and UTC hour (168 rows): `events`, `users` and `share_of_events` over the last 28
reporting days.

## Users

### mart_product__user_days (internal)

One row per day, account and user with an event: `events`, `qualifying_events`, `features_used`,
`organizations`, `first_event_at_utc`, `last_event_at_utc`. Daily, weekly and monthly active users and
engagement read it.

### mart_product__user_weeks (internal)

One row per week, account and user with an event: `events`, `qualifying_events`, `active_days` (1 to 7),
`sessions`, `session_minutes`. Lifecycle, retention, the power-user curve and the account weeks read it.

### mart_product__users (product accounts)

One row per account and user: `first_seen_at_utc`, `last_seen_at_utc`, `first_week` (the cohort),
`last_week`, `active_days`, `active_weeks`, `events`, `qualifying_events`, `sessions`, `is_activated`,
`days_since_last_seen`, `user_status` (active within 7 days of the business date, lapsing within 28, dormant).

### mart_product__active_users_daily (product engagement)

One row per reporting day: `daily_active_users`, `weekly_active_users` (7 days ending that day),
`monthly_active_users` (28 days), `accounts_with_events`, `dau_mau_ratio`, `wau_mau_ratio`. Users with any
event; the metric's active accounts are on `mart_product__weekly_active`.

### mart_product__user_lifecycle (product engagement)

One row per reporting week: `active_users` = `new_users` + `retained_users` + `resurrected_users`;
`churned_users` (active the week before, not this week); `user_quick_ratio` (new and resurrected over
churned). `tests/product/assert_user_lifecycle_balances.sql` checks both balances.

### mart_product__user_retention (product engagement)

One row per cohort week and week since (`cohort_week`, `weeks_since_first`): `week_start` measured,
`is_complete`, `cohort_users`, `retained_users`, `retention_rate`. Week 0 is always 1.

### mart_product__power_user_curve (product engagement)

One row per week and number of active days (1 to 7): `users`, `weekly_users`, `share_of_weekly_users`.

## Features and funnels

### mart_product__feature_usage_weekly (internal)

One row per week, account and tracked feature used: `events`, `users`, `sessions`, `days_used`,
`first_used_at_utc`, `last_used_at_utc`. Each event once (`tests/product/assert_feature_use_counts_each_event_once.sql`).
Adoption, the adoption page, feature retention and the account weeks read it.

### mart_product__feature_adoption (product features)

One row per account and tracked feature it used: first and last use, `weeks_used`, `recent_weeks_used` (of
the last 4 reporting weeks), `events`, `sessions`, `peak_weekly_users`, `days_to_first_use` (from the
account's first event), `adoption_stage` (habitual, adopted, tried).

### mart_product__feature_adoption_weekly (product features)

One row per reporting week and tracked feature: `accounts_using`, `users`, `events`, `sessions`, the week's
`active_accounts` (from `mtr_active_accounts`) and `adoption_rate` (accounts using over active accounts).

### mart_product__feature_retention (product features)

One row per week and feature used the week before: `accounts_previous_week`, `accounts_retained`,
`feature_retention_rate`.

### mart_product__account_feature_profile (product features)

One row per account with a tracked feature: `features_used_ever`, `features_used_28d`, `core_breadth_28d`
(build and collaborate features), a flag per feature for the last 28 days, `primary_feature`.

### mart_product__onboarding_steps (internal)

One row per account, user and onboarding step reached: `step` (1 first event, 2 viewed a dashboard, 3 ran a
query, 4 created a report, 5 shared a report, 6 invited a teammate), `step_name`, `reached_at_utc`,
`hours_from_first_event`, `cohort_week`. Steps in order, within 14 days.

### mart_product__activation_funnel (product features)

One row per cohort week and step reached: `users`, `conversion_from_previous`, `conversion_from_first`,
`median_hours_from_first_event`, `is_window_closed` (every user's 14 days are over by the business date).

### mart_product__session_funnel (product features)

One row per week and step of the report loop reached (1 session, 2 ran a query, 3 created a report, 4 shared
a report): `sessions`, `conversion_from_previous`, `conversion_from_session`, `is_complete`.

## Organizations and accounts

### mart_product__organizations (product accounts)

One row per Siskin organization with events: the `account_id` its latest event counts for, the account's
`account_name` and `segment` today, `is_crm_account` (the CRM holds the account), first and last seen,
`users`, `events`, `qualifying_events`, `weeks_with_events`.

### mart_product__workspace_activity (product accounts)

One row per week, account and organization: `events`, `qualifying_events`, `users`, `active_days`,
`sessions`, `share_of_account_events`, `organizations_in_account`. The shares of an account's week add up to
one (`tests/product/assert_workspace_shares_add_up.sql`).

### mart_product__account_activity_weekly (internal)

One row per week and account with an event: `users`, `events`, `qualifying_events`, `active_days`,
`sessions`, `session_minutes`, `features_used`, `organizations`, and `is_active` (the metric counts the
account active that week). Engagement, monthly usage, segments, the weekly summary and customer health read
an account's weeks from here.

### mart_product__account_usage_monthly (product accounts)

One row per reporting month and account with events or active weeks: `active_weeks` (the metric's weeks
starting in the month, as `mart_finance__account_health` counts them), `users`, `peak_weekly_users`,
`events`, `qualifying_events`, `sessions`, `session_minutes`.

### mart_product__account_engagement (product accounts)

One row per account with an event: name, segment and owner today, first and last event day,
`days_since_last_event`, `users_28d`, `events_28d`, `events_previous_28d`, `qualifying_events_28d`,
`sessions_28d`, `active_weeks_4` and `active_weeks_12` (the metric), `core_breadth_28d`, `primary_feature`,
`event_trend` (new, rising, falling, steady, quiet) and `engagement_tier` (power, core, casual, dormant).

### mart_product__dormant_accounts (product accounts)

One row per dormant account: name, segment, owner, first and last event day, `days_since_last_event`,
`events_previous_28d`, `peak_weekly_users`, `lifetime_events`, `lifetime_active_weeks`, `last_active_week`,
and `call_order` (owned accounts first, the busiest first).

### mart_product__segment_weekly (product accounts)

One row per week and segment (today's; `Unknown` without a CRM account): `accounts_with_events`,
`accounts_active` (the metric), `users`, `events`, `qualifying_events`, `sessions`, `events_per_account`,
`users_per_account`.

### mart_product__weekly_summary (product engagement)

One row per reporting week: `weekly_active_users`, `new_users`, `churned_users`, `accounts_with_events`,
`active_accounts` (the metric), `events`, `sessions`, `median_session_seconds`, `events_per_user`,
`user_retention_rate`.

### mart_product__account_activation (product accounts)

One row per account with an event: `segment`, `crm_created_at_utc`, `first_event_at_utc`,
`first_qualifying_at_utc`, `first_week`, `days_from_crm_to_first_event`, `hours_to_first_qualifying`, and its
first 14 days: `users_first_14d`, `qualifying_events_first_14d`, `features_first_14d`, `is_activated`.
