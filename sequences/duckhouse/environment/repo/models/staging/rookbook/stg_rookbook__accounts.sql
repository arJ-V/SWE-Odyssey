with source as (

    select * from {{ source('rookbook', 'accounts') }}

),

fields as (

    select
        json->>'account_id' as account_id,
        json->>'name' as name,
        json->>'domain' as domain,
        json->>'segment' as segment,
        json->>'owner_email' as owner_email,
        json->>'country' as country,
        json->>'billing_ref' as billing_ref,
        json->>'created_at' as created_at,
        json->>'updated_at' as updated_at,
        json->>'churned_on' as churned_on,
        json->>'_extracted_at' as _extracted_at,
        dt,
        filename
    from source

),

renamed as (

    select
        account_id,
        name as account_name,
        domain,
        {{ clean_sentinel('segment', 'rookbook', 'text') }} as segment,
        {{ clean_sentinel('owner_email', 'rookbook', 'text') }} as owner_email,
        country,
        {{ clean_sentinel('billing_ref', 'rookbook', 'text') }} as billing_ref,
        {{ to_utc_ts('created_at', 'rookbook_local') }} as created_at_utc,
        {{ to_utc_ts('updated_at', 'rookbook_local') }} as updated_at_utc,
        cast({{ clean_sentinel('churned_on', 'rookbook', 'date') }} as date) as churned_on,
        {{ to_utc_ts('_extracted_at', 'iso') }} as extracted_at_utc,
        {{ dh_drop_meta() }}
    from fields

)

select * from renamed
