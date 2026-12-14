{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='ticket_event_id',
        on_schema_change='fail'
    )
}}

-- Support ticket events: the house's incremental fact (ADR 0007). A nightly run reads the drops of
-- the last late_window_days days before the newest one it holds, keys on Plover's event number and
-- keeps one delivery of each event.
with events as (

    select * from {{ ref('stg_plover__ticket_events') }}
    {% if is_incremental() %}
    where _drop_dt >= (select max(_drop_dt) from {{ this }}) - interval {{ var('late_window_days') }} day
    {% endif %}

),

tickets as (

    select ticket_id, account_id, priority from {{ ref('stg_plover__tickets') }}

)

select
    cast(events.ticket_event_id as bigint) as ticket_event_id,
    cast(events.ticket_id as bigint) as ticket_id,
    coalesce(tickets.account_id, 'UNMAPPED') as account_id,
    tickets.priority,
    events.event_type,
    events.actor,
    events.assignee,
    events.occurred_at_utc,
    events._drop_dt,
    events._batch_id,
    events._source_file
from events
left join tickets on tickets.ticket_id = events.ticket_id
{{ dh_latest('events.ticket_event_id', 'events._drop_dt desc, events._batch_id desc') }}
