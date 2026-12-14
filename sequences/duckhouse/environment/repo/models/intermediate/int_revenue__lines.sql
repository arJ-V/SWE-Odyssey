-- Revenue lines (tax excluded) by the UTC month of their invoice, in USD at that month's rate.
with lines as (

    select * from {{ ref('stg_tallybird__invoice_lines') }}
    where kind <> 'tax'

),

invoices as (

    select * from {{ ref('stg_tallybird__invoices') }}

),

crosswalk as (

    select * from {{ ref('int_accounts__crosswalk') }}

),

fx as (

    select * from {{ ref('fx_monthly') }}

)

select
    lines.line_id,
    lines.invoice_id,
    invoices.customer_ref,
    coalesce(crosswalk.account_id, 'UNMAPPED') as account_id,
    date_trunc('month', invoices.issued_at_utc)::date as month,
    invoices.currency,
    lines.amount_minor,
    {{ dh_minor_to_usd('lines.amount_minor', 'fx.usd_per_unit') }} as amount_usd,
    invoices.first_drop_dt
from lines
join invoices on invoices.invoice_id = lines.invoice_id
left join crosswalk on crosswalk.customer_ref = invoices.customer_ref
left join fx on fx.month = date_trunc('month', invoices.issued_at_utc)::date and fx.currency = invoices.currency
