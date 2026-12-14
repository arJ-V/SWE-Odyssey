with source as (

    select * from {{ source('tallybird', 'customers') }}

),

renamed as (

    select
        customer_ref,
        name as customer_name,
        currency,
        country,
        {{ to_utc_ts('created_at', 'tallybird_local') }} as created_at_utc,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
{{ dh_latest('customer_ref', '_drop_dt desc, _batch_id desc') }}
