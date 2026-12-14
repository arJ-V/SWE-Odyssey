-- The collection effectiveness index per month (ADR 0011): of everything that could have been collected in
-- the month (owed on invoices at its start plus invoiced in it), the share that was, leaving out what is owed
-- at the month's measured instant but not yet due, which nobody could have collected. 1 is every collectible
-- dollar collected. Credits are left out: they settle nothing in cash. What was owed on invoices at the
-- month's start is what is owed at its end, less what was invoiced, plus what was collected.
with summary as (

    select month, invoiced_usd, collected_usd, invoices_outstanding_usd
    from {{ ref('mart_receivables__ar_rollforward_summary') }}

),

current_owed as (

    select month, sum(current_usd) as current_usd
    from {{ ref('mart_receivables__ar_aging') }}
    group by month

),

measured as (

    select
        summary.month,
        summary.invoices_outstanding_usd - summary.invoiced_usd + summary.collected_usd as opening_invoices_usd,
        summary.invoiced_usd,
        summary.collected_usd,
        coalesce(current_owed.current_usd, 0) as closing_current_usd
    from summary
    left join current_owed on current_owed.month = summary.month

)

select
    month,
    cast(opening_invoices_usd as decimal(18, 2)) as opening_invoices_usd,
    cast(invoiced_usd as decimal(18, 2)) as invoiced_usd,
    cast(collected_usd as decimal(18, 2)) as collected_usd,
    cast(closing_current_usd as decimal(18, 2)) as closing_current_usd,
    cast(round(
        collected_usd / nullif(opening_invoices_usd + invoiced_usd - closing_current_usd, 0),
        4) as double) as collection_effectiveness
from measured
