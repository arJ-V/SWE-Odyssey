-- Monthly revenue per account for the board pack, from the Airflow days.
with lines as (

    select invoice_id, amount_minor
    from {{ source('tallybird_legacy', 'invoice_lines') }}
    where kind <> 'tax'

),

invoices as (

    select invoice_id, customer_ref, currency, {{ parse_tb_time('issued_at') }} as issued_at
    from {{ source('tallybird_legacy', 'invoices') }}
    qualify row_number() over (partition by invoice_id order by _revision desc) = 1

),

credit_notes as (

    select customer_ref, currency, amount_minor, {{ parse_tb_time('issued_at') }} as issued_at
    from {{ source('tallybird_legacy', 'credit_notes') }}
    where {{ parse_tb_time('voided_at') }} = timestamp '1900-01-01 00:00:00'

),

amounts as (

    select
        date_trunc('month', invoices.issued_at)::date as month,
        invoices.customer_ref,
        invoices.currency,
        lines.amount_minor as line_minor,
        0 as credit_minor
    from lines
    join invoices on invoices.invoice_id = lines.invoice_id
    union all
    select
        date_trunc('month', issued_at)::date as month,
        customer_ref,
        currency,
        0 as line_minor,
        amount_minor as credit_minor
    from credit_notes

),

fx as (

    select * from {{ ref('fx_monthly') }}

),

crosswalk as (

    select * from {{ ref('int_accounts__crosswalk') }}

),

converted as (

    select
        amounts.month,
        coalesce(crosswalk.account_id, 'UNMAPPED') as account_id,
        {{ dh_minor_to_usd('amounts.line_minor', 'fx.usd_per_unit') }} as line_usd,
        {{ dh_minor_to_usd('amounts.credit_minor', 'fx.usd_per_unit') }} as credit_usd
    from amounts
    left join fx on fx.month = amounts.month and fx.currency = amounts.currency
    left join crosswalk on crosswalk.customer_ref = amounts.customer_ref

)

select
    month,
    account_id,
    cast(sum(line_usd) as decimal(18, 2)) as lines_usd,
    cast(sum(credit_usd) as decimal(18, 2)) as credits_usd,
    cast(sum(line_usd) - sum(credit_usd) as decimal(18, 2)) as net_revenue_usd
from converted
group by month, account_id
