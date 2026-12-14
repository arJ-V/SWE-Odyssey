with source as (

    select * from {{ source('tallybird', 'invoices') }}

),

renamed as (

    select
        invoice_id,
        customer_ref,
        currency,
        status,
        {{ to_utc_ts('issued_at', 'tallybird_local') }} as issued_at_utc,
        {{ to_utc_ts(clean_sentinel('paid_at', 'tallybird', 'ts'), 'tallybird_local') }} as paid_at_utc,
        {{ to_utc_ts('period_start', 'tallybird_local') }} as period_start_utc,
        {{ to_utc_ts('period_end', 'tallybird_local') }} as period_end_utc,
        cast(amount_due_minor as bigint) as amount_due_minor,
        cast(_revision as integer) as _revision,
        {{ dh_drop_meta() }}
    from source

)

select
    *,
    min(_drop_dt) over (partition by invoice_id) as first_drop_dt,
    max(_drop_dt) over (partition by invoice_id) as last_drop_dt
from renamed
{{ dh_latest('invoice_id', '_revision desc, _drop_dt desc, _batch_id desc') }}
