-- The month's receivables roll-forward for finance's balance-sheet pack (ADR 0011): the accounts'
-- roll-forwards added up, with the aging's past-due part and the allowance at the month's measured instant.
-- Net receivables are what is owed less the allowance.
with months as (

    select month, is_closed from {{ ref('int_movements__months') }}

),

rollforward as (

    select
        month,
        sum(opening_balance_usd) as opening_balance_usd,
        sum(invoiced_usd) as invoiced_usd,
        sum(collected_usd) as collected_usd,
        sum(credited_usd) as credited_usd,
        sum(closing_balance_usd) as closing_balance_usd,
        count(*) filter (where closing_balance_usd < 0) as accounts_in_credit
    from {{ ref('mart_receivables__ar_rollforward') }}
    group by month

),

aging as (

    select month, sum(outstanding_usd) as outstanding_usd, sum(past_due_usd) as past_due_usd
    from {{ ref('mart_receivables__ar_aging') }}
    group by month

),

allowance as (

    select month, sum(allowance_usd) as allowance_usd
    from {{ ref('mart_receivables__bad_debt_allowance') }}
    group by month

)

select
    months.month,
    months.is_closed,
    cast(coalesce(rollforward.opening_balance_usd, 0) as decimal(18, 2)) as opening_balance_usd,
    cast(coalesce(rollforward.invoiced_usd, 0) as decimal(18, 2)) as invoiced_usd,
    cast(coalesce(rollforward.collected_usd, 0) as decimal(18, 2)) as collected_usd,
    cast(coalesce(rollforward.credited_usd, 0) as decimal(18, 2)) as credited_usd,
    cast(coalesce(rollforward.closing_balance_usd, 0) as decimal(18, 2)) as closing_balance_usd,
    cast(coalesce(aging.outstanding_usd, 0) as decimal(18, 2)) as invoices_outstanding_usd,
    cast(coalesce(aging.past_due_usd, 0) as decimal(18, 2)) as past_due_usd,
    cast(coalesce(allowance.allowance_usd, 0) as decimal(18, 2)) as allowance_usd,
    cast(coalesce(rollforward.closing_balance_usd, 0) - coalesce(allowance.allowance_usd, 0) as decimal(18, 2))
        as net_receivables_usd,
    cast(coalesce(rollforward.accounts_in_credit, 0) as bigint) as accounts_in_credit
from months
left join rollforward on rollforward.month = months.month
left join aging on aging.month = months.month
left join allowance on allowance.month = months.month
