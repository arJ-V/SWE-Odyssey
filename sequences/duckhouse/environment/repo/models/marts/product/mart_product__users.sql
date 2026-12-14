-- Every product user (ADR 0012): one row per account and Siskin user, from the user's first event to their
-- last, with how much they did, whether they ever reached a qualifying event, and where they stand at the
-- business date: active (an event in the last 7 days), lapsing (in the last 28) or dormant.
with days as (

    select * from {{ ref('mart_product__user_days') }}

),

weeks as (

    select account_id, user_id, count(*) as active_weeks, sum(sessions) as sessions
    from {{ ref('mart_product__user_weeks') }}
    group by account_id, user_id

),

calendar as (

    select max(day) as business_date from {{ ref('int_product__days') }}

),

users as (

    select
        account_id,
        user_id,
        min(first_event_at_utc) as first_seen_at_utc,
        max(last_event_at_utc) as last_seen_at_utc,
        count(*) as active_days,
        sum(events) as events,
        sum(qualifying_events) as qualifying_events,
        max(organizations) as max_organizations_in_a_day
    from days
    group by account_id, user_id

)

select
    users.account_id,
    users.user_id,
    users.first_seen_at_utc,
    users.last_seen_at_utc,
    date_trunc('week', users.first_seen_at_utc)::date as first_week,
    date_trunc('week', users.last_seen_at_utc)::date as last_week,
    users.active_days,
    coalesce(weeks.active_weeks, 0) as active_weeks,
    users.events,
    users.qualifying_events,
    coalesce(weeks.sessions, 0) as sessions,
    users.qualifying_events > 0 as is_activated,
    date_diff('day', users.last_seen_at_utc::date, calendar.business_date) as days_since_last_seen,
    case
        when date_diff('day', users.last_seen_at_utc::date, calendar.business_date) < 7 then 'active'
        when date_diff('day', users.last_seen_at_utc::date, calendar.business_date) < 28 then 'lapsing'
        else 'dormant'
    end as user_status
from users
cross join calendar
left join weeks on weeks.account_id = users.account_id and weeks.user_id = users.user_id
