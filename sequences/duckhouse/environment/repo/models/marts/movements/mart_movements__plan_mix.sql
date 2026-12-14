-- The plan mix per month (ADR 0010): for each of our plans, the paying accounts on it, its MRR and its
-- share of the month's MRR, and the average MRR per account on the plan.
with basis as (

    select month, account_id, plan_code, mrr_usd from {{ ref('mart_movements__mrr_basis') }}

),

totals as (

    select month, sum(mrr_usd) as month_mrr_usd from basis group by month

),

plans as (

    select
        basis.month,
        basis.plan_code,
        count(distinct basis.account_id) filter (where basis.account_id <> 'UNMAPPED') as paying_accounts,
        sum(basis.mrr_usd) as plan_mrr_usd,
        sum(basis.mrr_usd) filter (where basis.account_id <> 'UNMAPPED') as attributed_mrr_usd
    from basis
    group by basis.month, basis.plan_code

)

select
    cast(plans.month as date) as month,
    plans.plan_code,
    cast(plans.paying_accounts as bigint) as paying_accounts,
    cast(plans.plan_mrr_usd as decimal(18, 2)) as plan_mrr_usd,
    cast(round(plans.plan_mrr_usd / nullif(totals.month_mrr_usd, 0), 4) as double) as share_of_mrr,
    cast(plans.attributed_mrr_usd / nullif(plans.paying_accounts, 0) as decimal(18, 2)) as average_account_mrr_usd
from plans
join totals on totals.month = plans.month
