-- One row per product session (ADR 0012): who, where, when, how long, and what was done in it. A session's
-- duration runs from its first event to its last, so a session of one event lasts zero seconds and is a
-- bounce.
with events as (

    select * from {{ ref('mart_product__events') }}

),

sessions as (

    select * from {{ ref('mart_product__event_sessions') }}

),

joined as (

    select
        sessions.session_id,
        sessions.event_seq,
        events.account_id,
        events.org_id,
        events.user_id,
        events.event_at_utc,
        events.event_name,
        events.feature,
        events.is_qualifying,
        events.is_tracked_feature
    from events
    join sessions
        on sessions.event_id = events.event_id
        and sessions.event_at_utc = events.event_at_utc

)

select
    session_id,
    min(account_id) as account_id,
    min(org_id) as org_id,
    min(user_id) as user_id,
    min(event_at_utc) as started_at_utc,
    max(event_at_utc) as ended_at_utc,
    date_diff('second', min(event_at_utc), max(event_at_utc)) as duration_seconds,
    count(*) as events,
    count(*) filter (where is_qualifying) as qualifying_events,
    count(distinct feature) filter (where is_tracked_feature) as features_used,
    arg_min(event_name, event_seq) as entry_event,
    arg_max(event_name, event_seq) as exit_event,
    count(*) = 1 as is_bounce,
    count(*) filter (where is_qualifying) > 0 as is_qualifying_session,
    min(event_at_utc)::date as session_day,
    date_trunc('week', min(event_at_utc))::date as week_start
from joined
group by session_id
