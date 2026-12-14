-- Days sales outstanding per month (ADR 0011), by the three-month average method finance uses:
-- what was owed at the month's measured instant over what was invoiced in the three months up to it,
-- times the days in those three months. Best possible DSO counts only what was not yet due; the
-- difference is the average days delinquent.
with months as (

    select
        month,
        measured_at_utc,
        cast(month - interval 2 month as timestamp) as window_starts_at_utc
    from {{ ref('int_movements__months') }}

),

invoices as (

    select issued_at_utc, amount_due_usd from {{ ref('int_ar__invoices') }}
    where not is_void

),

invoiced as (

    select months.month, sum(invoices.amount_due_usd) as invoiced_3m_usd
    from months
    join invoices
        on invoices.issued_at_utc >= months.window_starts_at_utc
        and invoices.issued_at_utc < months.measured_at_utc
    group by months.month

),

aging as (

    select month, sum(outstanding_usd) as outstanding_usd, sum(current_usd) as current_usd
    from {{ ref('mart_receivables__ar_aging') }}
    group by month

),

measured as (

    select
        months.month,
        epoch(months.measured_at_utc - months.window_starts_at_utc) / 86400.0 as window_days,
        coalesce(aging.outstanding_usd, 0) as outstanding_usd,
        coalesce(aging.current_usd, 0) as current_usd,
        coalesce(invoiced.invoiced_3m_usd, 0) as invoiced_3m_usd
    from months
    left join aging on aging.month = months.month
    left join invoiced on invoiced.month = months.month

)

select
    month,
    cast(round(window_days, 2) as double) as window_days,
    cast(outstanding_usd as decimal(18, 2)) as outstanding_usd,
    cast(invoiced_3m_usd as decimal(18, 2)) as invoiced_3m_usd,
    cast(round(outstanding_usd / nullif(invoiced_3m_usd, 0) * window_days, 1) as double) as dso_days,
    cast(round(current_usd / nullif(invoiced_3m_usd, 0) * window_days, 1) as double) as best_possible_dso_days,
    cast(round((outstanding_usd - current_usd) / nullif(invoiced_3m_usd, 0) * window_days, 1) as double)
        as average_days_delinquent
from measured
