-- Net and gross revenue retention (ADR 0010). For each month and window (1, 3 and 12 months), the cohort
-- is every account with MRR at the window's start; NRR is the cohort's MRR in the month over its MRR then,
-- GRR the same with each account's MRR capped at where it started, so expansion never offsets churn.
-- Accounts that joined since are not in the cohort; MRR no account owns is never in one. A window reaching
-- before the first reporting month has no row.
with months as (

    select month, month_index from {{ ref('int_movements__months') }}

),

windows as (

    select * from (values (1), (3), (12)) as w(window_months)

),

balances as (

    select month, account_id, closing_mrr_usd
    from {{ ref('mart_movements__account_months') }}
    where account_id <> 'UNMAPPED'

),

frames as (

    select months.month, windows.window_months, starts.month as start_month
    from months
    cross join windows
    join months as starts on starts.month_index = months.month_index - windows.window_months

),

cohort as (

    select
        frames.month,
        frames.window_months,
        balances.account_id,
        balances.closing_mrr_usd as starting_mrr_usd,
        coalesce(latest.closing_mrr_usd, 0) as ending_mrr_usd
    from frames
    join balances on balances.month = frames.start_month and balances.closing_mrr_usd > 0
    left join balances as latest on latest.account_id = balances.account_id and latest.month = frames.month

),

totals as (

    select
        month,
        window_months,
        count(*) as cohort_accounts,
        count(*) filter (where ending_mrr_usd > 0) as retained_accounts,
        sum(starting_mrr_usd) as starting_mrr_usd,
        sum(ending_mrr_usd) as ending_mrr_usd,
        sum(least(ending_mrr_usd, starting_mrr_usd)) as retained_mrr_usd
    from cohort
    group by month, window_months

)

select
    cast(month as date) as month,
    cast(window_months as integer) as window_months,
    cast(cohort_accounts as bigint) as cohort_accounts,
    cast(retained_accounts as bigint) as retained_accounts,
    cast(starting_mrr_usd as decimal(18, 2)) as starting_mrr_usd,
    cast(ending_mrr_usd as decimal(18, 2)) as ending_mrr_usd,
    cast(retained_mrr_usd as decimal(18, 2)) as retained_mrr_usd,
    cast(round(ending_mrr_usd / nullif(starting_mrr_usd, 0), 4) as double) as net_revenue_retention,
    cast(round(retained_mrr_usd / nullif(starting_mrr_usd, 0), 4) as double) as gross_revenue_retention
from totals
