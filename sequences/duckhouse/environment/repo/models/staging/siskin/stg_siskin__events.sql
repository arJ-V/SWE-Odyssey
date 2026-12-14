with source as (

    select * from {{ source('siskin', 'events') }}

),

renamed as (

    select
        cast({{ clean_sentinel('org_id', 'siskin', 'int') }} as bigint) as org_id,
        cast(event_id as bigint) as event_id,
        user_id,
        lower(user_email) as user_email,
        event_name,
        {{ to_utc_ts('event_ts_ms', 'epoch_ms') }} as event_at_utc,
        props,
        coalesce(lower(user_email) like '%@corp.example', false) as is_staff,
        coalesce(user_id like 'synth-%', false) as is_monitor,
        file_row_number as _file_row,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
