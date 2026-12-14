-- Net and gross revenue retention by sales segment (ADR 0010), for the segment leads. As in
-- mart_movements__net_retention, but each account counts in the segment the account history gave it at
-- the window's start (ADR 0006), so an account that moved segment since stays with the cohort it began in.
-- MRR no account owns is never in a cohort.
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

segments as (

    select month, account_id, segment from {{ ref('mart_movements__account_status_months') }}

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
        coalesce(segments.segment, 'Unassigned') as segment,
        balances.account_id,
        balances.closing_mrr_usd as starting_mrr_usd,
        coalesce(latest.closing_mrr_usd, 0) as ending_mrr_usd
    from frames
    join balances on balances.month = frames.start_month and balances.closing_mrr_usd > 0
    left join balances as latest on latest.account_id = balances.account_id and latest.month = frames.month
    left join segments on segments.account_id = balances.account_id and segments.month = frames.start_month

)

select
    cast(month as date) as month,
    cast(window_months as integer) as window_months,
    segment,
    cast(count(*) as bigint) as cohort_accounts,
    cast(sum(starting_mrr_usd) as decimal(18, 2)) as starting_mrr_usd,
    cast(sum(ending_mrr_usd) as decimal(18, 2)) as ending_mrr_usd,
    cast(round(sum(ending_mrr_usd) / nullif(sum(starting_mrr_usd), 0), 4) as double) as net_revenue_retention,
    cast(round(sum(least(ending_mrr_usd, starting_mrr_usd)) / nullif(sum(starting_mrr_usd), 0), 4) as double)
        as gross_revenue_retention
from cohort
group by month, window_months, segment
