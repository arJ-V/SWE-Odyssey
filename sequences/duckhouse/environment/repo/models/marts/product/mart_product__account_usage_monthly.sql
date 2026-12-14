-- Product usage per account and reporting month (ADR 0012), for account reviews and the close pack's usage
-- tab: the weeks the account was active (the metric active_accounts, counted by the month its week starts
-- in, as mart_finance__account_health counts them), its users in the month, its peak weekly users, events
-- and sessions.
with months as (

    select month from {{ ref('int_calendar__months') }}

),

active as (

    select date_trunc('month', period_start)::date as month, account_id, count(*) as active_weeks
    from {{ ref('mtr_active_accounts') }}
    group by 1, 2

),

users as (

    select
        date_trunc('month', day)::date as month,
        account_id,
        count(distinct user_id) as users,
        sum(events) as events,
        sum(qualifying_events) as qualifying_events
    from {{ ref('mart_product__user_days') }}
    group by 1, 2

),

weeks as (

    select
        date_trunc('month', week_start)::date as month,
        account_id,
        max(users) as peak_weekly_users,
        sum(sessions) as sessions,
        sum(session_minutes) as session_minutes
    from {{ ref('mart_product__account_activity_weekly') }}
    group by 1, 2

),

keys as (

    select month, account_id from active
    union
    select month, account_id from users

)

select
    keys.month,
    keys.account_id,
    coalesce(active.active_weeks, 0) as active_weeks,
    coalesce(users.users, 0) as users,
    coalesce(weeks.peak_weekly_users, 0) as peak_weekly_users,
    coalesce(users.events, 0) as events,
    coalesce(users.qualifying_events, 0) as qualifying_events,
    coalesce(weeks.sessions, 0) as sessions,
    coalesce(weeks.session_minutes, 0) as session_minutes
from keys
join months on months.month = keys.month
left join active on active.month = keys.month and active.account_id = keys.account_id
left join users on users.month = keys.month and users.account_id = keys.account_id
left join weeks on weeks.month = keys.month and weeks.account_id = keys.account_id
