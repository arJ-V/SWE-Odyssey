with source as (

    select * from {{ source('plover', 'ticket_events') }}

),

renamed as (

    select
        event_id as ticket_event_id,
        ticket_id,
        event_type,
        actor,
        {{ clean_sentinel('assignee', 'plover', 'text') }} as assignee,
        {{ to_utc_ts('occurred_ts', 'epoch_s') }} as occurred_at_utc,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
