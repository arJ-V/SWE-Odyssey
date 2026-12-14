-- Sessions per reporting day (ADR 0012): how many, by how many users, how long they last, how many bounce
-- and how many get something done. A session belongs to the day it started. Days without a session show
-- zeros.
with days as (

    select day, week_start from {{ ref('int_product__days') }}

),

sessions as (

    select * from {{ ref('mart_product__sessions') }}

),

daily as (

    select
        session_day as day,
        count(*) as sessions,
        count(distinct (account_id, user_id)) as users,
        median(duration_seconds) as median_duration_seconds,
        avg(duration_seconds) as average_duration_seconds,
        avg(events) as average_events,
        count(*) filter (where is_bounce) as bounced_sessions,
        count(*) filter (where is_qualifying_session) as qualifying_sessions
    from sessions
    group by session_day

)

select
    days.day,
    days.week_start,
    coalesce(daily.sessions, 0) as sessions,
    coalesce(daily.users, 0) as users,
    round(coalesce(daily.sessions, 0) / nullif(daily.users, 0), 2) as sessions_per_user,
    daily.median_duration_seconds,
    round(daily.average_duration_seconds, 1) as average_duration_seconds,
    round(daily.average_events, 2) as average_events_per_session,
    round(daily.bounced_sessions / nullif(daily.sessions, 0), 4) as bounce_rate,
    round(daily.qualifying_sessions / nullif(daily.sessions, 0), 4) as qualifying_session_rate
from days
left join daily on daily.day = days.day
