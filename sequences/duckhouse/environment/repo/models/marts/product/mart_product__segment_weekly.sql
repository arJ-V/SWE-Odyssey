-- Product use by sales segment and week (ADR 0012): accounts with events, their users, events and sessions,
-- and the events per account. An account sits in the segment the CRM gives it today (dim_accounts); accounts
-- the CRM does not hold are segment `Unknown`.
with activity as (

    select * from {{ ref('mart_product__account_activity_weekly') }}

),

accounts as (

    select account_id, segment from {{ ref('dim_accounts') }}

)

select
    activity.week_start,
    coalesce(accounts.segment, 'Unknown') as segment,
    count(*) as accounts_with_events,
    count(*) filter (where activity.is_active) as accounts_active,
    sum(activity.users) as users,
    sum(activity.events) as events,
    sum(activity.qualifying_events) as qualifying_events,
    sum(activity.sessions) as sessions,
    round(sum(activity.events) / count(*), 2) as events_per_account,
    round(sum(activity.users) / count(*), 2) as users_per_account
from activity
left join accounts on accounts.account_id = activity.account_id
group by activity.week_start, coalesce(accounts.segment, 'Unknown')
