-- Product's weekly page (ADR 0012): one row per reporting week with the week's users (from the lifecycle),
-- the accounts with events, the active accounts of the metric active_accounts (read from the metric, ADR
-- 0004), sessions, and how many of the week before's users came back.
with weeks as (

    select week_start, is_complete from {{ ref('int_product__weeks') }}

),

lifecycle as (

    select * from {{ ref('mart_product__user_lifecycle') }}

),

accounts as (

    select week_start, count(*) as accounts_with_events, sum(events) as events
    from {{ ref('mart_product__account_activity_weekly') }}
    group by week_start

),

active as (

    select period_start as week_start, count(distinct account_id) as active_accounts
    from {{ ref('mtr_active_accounts') }}
    group by period_start

),

sessions as (

    select week_start, count(*) as sessions, median(duration_seconds) as median_session_seconds
    from {{ ref('mart_product__sessions') }}
    group by week_start

)

select
    weeks.week_start,
    weeks.is_complete,
    lifecycle.active_users as weekly_active_users,
    lifecycle.new_users,
    lifecycle.churned_users,
    coalesce(accounts.accounts_with_events, 0) as accounts_with_events,
    coalesce(active.active_accounts, 0) as active_accounts,
    coalesce(accounts.events, 0) as events,
    coalesce(sessions.sessions, 0) as sessions,
    sessions.median_session_seconds,
    round(coalesce(accounts.events, 0) / nullif(lifecycle.active_users, 0), 2) as events_per_user,
    round(lifecycle.retained_users / nullif(lifecycle.retained_users + lifecycle.churned_users, 0), 4)
        as user_retention_rate
from weeks
join lifecycle on lifecycle.week_start = weeks.week_start
left join accounts on accounts.week_start = weeks.week_start
left join active on active.week_start = weeks.week_start
left join sessions on sessions.week_start = weeks.week_start
