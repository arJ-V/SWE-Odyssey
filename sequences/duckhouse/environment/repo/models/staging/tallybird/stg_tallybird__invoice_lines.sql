with source as (

    select * from {{ source('tallybird', 'invoice_lines') }}

),

renamed as (

    select
        line_id,
        invoice_id,
        cast(_revision as integer) as _revision,
        cast(line_no as integer) as line_no,
        kind,
        {{ clean_sentinel('plan_code', 'tallybird', 'text') }} as plan_code,
        cast({{ clean_sentinel('quantity', 'tallybird', 'int') }} as integer) as quantity,
        cast({{ clean_sentinel('unit_amount_minor', 'tallybird', 'int') }} as bigint) as unit_amount_minor,
        cast(amount_minor as bigint) as amount_minor,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
