-- ADR 0012: every product event is in exactly one session. The sessions' events add up to the product events,
-- and each session's events are numbered 1 to its size without a gap. Returns what does not hold.
with events as (

    select count(*) as events from {{ ref('mart_product__events') }}

),

sessions as (

    select coalesce(sum(events), 0) as events from {{ ref('mart_product__sessions') }}

),

numbering as (

    select session_id, count(*) as events, max(event_seq) as last_seq, min(event_seq) as first_seq
    from {{ ref('mart_product__event_sessions') }}
    group by session_id

)

select 'totals' as what, cast(events.events as varchar) as expected, cast(sessions.events as varchar) as got
from events
cross join sessions
where events.events <> sessions.events
union all
select 'numbering of ' || session_id, cast(events as varchar), cast(last_seq as varchar)
from numbering
where last_seq <> events or first_seq <> 1
