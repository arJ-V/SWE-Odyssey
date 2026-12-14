{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='event_id',
        on_schema_change='fail'
    )
}}

-- Product events of organizations (anonymous visitors are not product activity), with the account
-- each organization's number names.
with events as (

    select * from {{ ref('stg_siskin__events') }}
    where org_id is not null
    {% if is_incremental() %}
      and event_at_utc > (select max(event_at_utc) from {{ this }})
    {% endif %}

),

catalog as (

    select * from {{ ref('siskin_event_catalog') }}

)

select
    events.org_id,
    events.event_id,
    {{ dh_account_key('events.org_id', 'siskin') }} as account_id,
    events.user_id,
    events.event_name,
    coalesce(catalog.qualifies, false) as is_qualifying,
    events.is_staff,
    events.is_monitor,
    events.event_at_utc,
    events._drop_dt,
    events._batch_id,
    events._source_file
from events
left join catalog on catalog.event_name = events.event_name
{% if not is_incremental() %}
{{ dh_latest('events.event_id, events.event_at_utc', 'events._drop_dt, events._batch_id') }}
{% endif %}
