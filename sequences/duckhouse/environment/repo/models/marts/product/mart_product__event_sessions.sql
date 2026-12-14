-- The session of every product event (ADR 0012). A user's events in one organization form one session until
-- 30 minutes pass without one; the next event starts the next session. Sessions are ours, not Siskin's
-- (`session_started` is an event like any other and does not open a session by itself), so a session never
-- depends on which events a client happened to send. Keyed as the fact keys an event: the session models
-- join their events back on that key.
with events as (

    select event_id, event_at_utc, org_id, user_id
    from {{ ref('mart_product__events') }}

),

gaps as (

    select
        *,
        lag(event_at_utc) over (
            partition by org_id, user_id order by event_at_utc, event_id
        ) as previous_at_utc
    from events

),

starts as (

    select
        *,
        previous_at_utc is null
            or event_at_utc >= previous_at_utc + interval 30 minute as is_session_start
    from gaps

),

numbered as (

    select
        *,
        sum(case when is_session_start then 1 else 0 end) over (
            partition by org_id, user_id order by event_at_utc, event_id
            rows between unbounded preceding and current row
        ) as session_number
    from starts

)

select
    event_id,
    event_at_utc,
    cast(org_id as varchar) || ':' || user_id || ':' || cast(session_number as varchar) as session_id,
    cast(session_number as integer) as session_number,
    cast(row_number() over (
        partition by org_id, user_id, session_number order by event_at_utc, event_id
    ) as integer) as event_seq,
    is_session_start,
    case
        when is_session_start then null
        else date_diff('second', previous_at_utc, event_at_utc)
    end as seconds_since_previous
from numbered
