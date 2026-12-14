with source as (

    select * from {{ source('plover', 'tickets') }}

),

renamed as (

    select
        ticket_id,
        {{ dh_account_key(clean_sentinel('account_number', 'plover', 'int'), 'plover') }} as account_id,
        priority,
        channel,
        status,
        {{ to_utc_ts('created_ts', 'epoch_s') }} as created_at_utc,
        {{ to_utc_ts(clean_sentinel('solved_ts', 'plover', 'int'), 'epoch_s') }} as solved_at_utc,
        {{ to_utc_ts('updated_ts', 'epoch_s') }} as updated_at_utc,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
{{ dh_latest('ticket_id', 'updated_at_utc desc, _drop_dt desc, _batch_id desc') }}
