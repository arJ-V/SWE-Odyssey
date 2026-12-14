-- Revenue cohorts (ADR 0010): the MRR of each logo cohort (mart_movements__logo_cohorts) in every month
-- since it started, against what the cohort brought in its first month. MRR is the basis's, under today's
-- accounts; an account of the cohort that no MRR row names counts nothing.
with months as (

    select month, month_index from {{ ref('int_movements__months') }}

),

logos as (

    select account_id, min(month) as cohort_month
    from {{ ref('mart_movements__logo_months') }}
    where is_customer
    group by account_id

),

balances as (

    select month, account_id, closing_mrr_usd from {{ ref('mart_movements__account_months') }}

),

cohort_mrr as (

    select logos.cohort_month, months.month, coalesce(sum(balances.closing_mrr_usd), 0) as cohort_closing_mrr_usd
    from logos
    join months on months.month >= logos.cohort_month
    left join balances on balances.account_id = logos.account_id and balances.month = months.month
    group by logos.cohort_month, months.month

),

starts as (

    select cohort_month, cohort_closing_mrr_usd as starting_mrr_usd
    from cohort_mrr
    where month = cohort_month

)

select
    cast(cohort_mrr.cohort_month as date) as cohort_month,
    cast(cohort_mrr.month as date) as month,
    cast(current_month.month_index - start_month.month_index as integer) as months_since_start,
    cast(starts.starting_mrr_usd as decimal(18, 2)) as starting_mrr_usd,
    cast(cohort_mrr.cohort_closing_mrr_usd as decimal(18, 2)) as cohort_closing_mrr_usd,
    cast(round(cohort_mrr.cohort_closing_mrr_usd / nullif(starts.starting_mrr_usd, 0), 4) as double) as revenue_retention
from cohort_mrr
join starts on starts.cohort_month = cohort_mrr.cohort_month
join months as start_month on start_month.month = cohort_mrr.cohort_month
join months as current_month on current_month.month = cohort_mrr.month
