-- The receivables page of the board pack file (exports/board_pack.yml, ADR 0013): per month, what was owed
-- at the month's measured instant, the past-due share, days sales outstanding, the allowance and deferred
-- revenue.
with rollforward as (

    select month, is_closed, closing_balance_usd, invoices_outstanding_usd, past_due_usd, allowance_usd
    from {{ ref('mart_receivables__ar_rollforward_summary') }}

),

dso as (

    select month, dso_days from {{ ref('mart_receivables__dso') }}

),

deferred as (

    select month, closing_deferred_usd from {{ ref('mart_receivables__revenue_recognition') }}

)

select
    rollforward.month,
    rollforward.is_closed,
    rollforward.closing_balance_usd as receivables_usd,
    rollforward.past_due_usd,
    cast(round(rollforward.past_due_usd / nullif(rollforward.invoices_outstanding_usd, 0), 4) as double) as past_due_share,
    dso.dso_days,
    rollforward.allowance_usd,
    deferred.closing_deferred_usd as deferred_revenue_usd
from rollforward
left join dso on dso.month = rollforward.month
left join deferred on deferred.month = rollforward.month
