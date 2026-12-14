-- Feature use per account and week (ADR 0012): for every tracked feature (int_product__features) an account
-- used in a week, its events, the users who used it and the sessions it was used in. Feature adoption, its
-- weekly page and feature retention all read feature use from here. Each event is counted once: events and
-- their sessions are joined on the key the fact gives an event.
with events as (

    select * from {{ ref('mart_product__events') }}
    where is_tracked_feature

),

sessions as (

    select event_id, event_at_utc, session_id from {{ ref('mart_product__event_sessions') }}

)

select
    events.week_start,
    events.account_id,
    events.feature,
    min(events.feature_area) as feature_area,
    count(*) as events,
    count(distinct events.user_id) as users,
    count(distinct sessions.session_id) as sessions,
    count(distinct events.event_day) as days_used,
    min(events.event_at_utc) as first_used_at_utc,
    max(events.event_at_utc) as last_used_at_utc
from events
join sessions
    on sessions.event_id = events.event_id
    and sessions.event_at_utc = events.event_at_utc
group by events.week_start, events.account_id, events.feature
