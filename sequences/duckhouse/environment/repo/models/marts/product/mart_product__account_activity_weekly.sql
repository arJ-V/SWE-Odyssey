-- Product activity per account and week (ADR 0012): users, events, days with events, sessions, features and
-- workspaces, and whether the metric active_accounts counts the account active that week (read from the
-- metric, never recounted: ADR 0004). Account engagement, monthly usage and customer health read an
-- account's weeks from here.
with user_weeks as (

    select * from {{ ref('mart_product__user_weeks') }}

),

days as (

    select date_trunc('week', day)::date as week_start, account_id, count(distinct day) as active_days
    from {{ ref('mart_product__user_days') }}
    group by 1, 2

),

sessions as (

    select * from {{ ref('mart_product__account_sessions_weekly') }}

),

features as (

    select week_start, account_id, count(*) as features_used
    from {{ ref('mart_product__feature_usage_weekly') }}
    group by week_start, account_id

),

workspaces as (

    select week_start, account_id, max(organizations_in_account) as organizations
    from {{ ref('mart_product__workspace_activity') }}
    group by week_start, account_id

),

active as (

    select period_start as week_start, account_id
    from {{ ref('mtr_active_accounts') }}

),

weeks as (

    select
        week_start,
        account_id,
        count(*) as users,
        sum(events) as events,
        sum(qualifying_events) as qualifying_events
    from user_weeks
    group by week_start, account_id

)

select
    weeks.week_start,
    weeks.account_id,
    weeks.users,
    weeks.events,
    weeks.qualifying_events,
    days.active_days,
    coalesce(sessions.sessions, 0) as sessions,
    coalesce(sessions.session_minutes, 0) as session_minutes,
    coalesce(features.features_used, 0) as features_used,
    coalesce(workspaces.organizations, 0) as organizations,
    active.account_id is not null as is_active
from weeks
join days on days.week_start = weeks.week_start and days.account_id = weeks.account_id
left join sessions on sessions.week_start = weeks.week_start and sessions.account_id = weeks.account_id
left join features on features.week_start = weeks.week_start and features.account_id = weeks.account_id
left join workspaces on workspaces.week_start = weeks.week_start and workspaces.account_id = weeks.account_id
left join active on active.week_start = weeks.week_start and active.account_id = weeks.account_id
