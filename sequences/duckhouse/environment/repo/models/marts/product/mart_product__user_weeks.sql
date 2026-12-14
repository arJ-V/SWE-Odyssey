-- What each user did each ISO week (ADR 0012): events, the days they were active, and their sessions. The
-- lifecycle, retention and the power-user curve read users' weeks from here.
with days as (

    select * from {{ ref('mart_product__user_days') }}

),

sessions as (

    select
        week_start,
        account_id,
        user_id,
        count(*) as sessions,
        sum(duration_seconds) as session_seconds
    from {{ ref('mart_product__sessions') }}
    group by week_start, account_id, user_id

),

weeks as (

    select
        date_trunc('week', day)::date as week_start,
        account_id,
        user_id,
        sum(events) as events,
        sum(qualifying_events) as qualifying_events,
        count(*) as active_days
    from days
    group by 1, 2, 3

)

select
    weeks.week_start,
    weeks.account_id,
    weeks.user_id,
    weeks.events,
    weeks.qualifying_events,
    weeks.active_days,
    coalesce(sessions.sessions, 0) as sessions,
    round(coalesce(sessions.session_seconds, 0) / 60.0, 1) as session_minutes
from weeks
left join sessions
    on sessions.week_start = weeks.week_start
    and sessions.account_id = weeks.account_id
    and sessions.user_id = weeks.user_id
