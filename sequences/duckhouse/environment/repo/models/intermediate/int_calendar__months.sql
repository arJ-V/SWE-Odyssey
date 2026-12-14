-- The reporting months: from the first month of invoice drops to the business date's month, with
-- finance's closes.
with bounds as (

    select
        date_trunc('month', min(first_drop_dt))::date as first_month,
        date_trunc('month', {{ dh_business_date() }})::date as last_month
    from {{ ref('stg_tallybird__invoices') }}

),

months as (

    select cast(series.month as date) as month
    from bounds,
        generate_series(bounds.first_month, bounds.last_month, interval 1 month) as series(month)

),

closes as (

    select month, closed_on from {{ ref('stg_finance_close__calendar') }}

)

select
    months.month,
    cast(months.month + interval 1 month as timestamp) as next_month_utc,
    closes.closed_on is not null as is_closed,
    closes.closed_on
from months
left join closes on closes.month = months.month
