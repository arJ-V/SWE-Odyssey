-- The MRR bridge per plan (ADR 0010): for each of our plans and month, opening MRR, its movements by type
-- and closing MRR. Plan changes show as plan_change_out on the plan an account left and plan_change_in on
-- the one it took, so the plans' bridges add up to the company's.
with months as (

    select month from {{ ref('int_movements__months') }}

),

plans as (

    select distinct plan_code from {{ ref('mart_movements__account_plan_months') }}

),

balances as (

    select month, plan_code, sum(opening_mrr_usd) as opening_mrr_usd, sum(closing_mrr_usd) as closing_mrr_usd
    from {{ ref('mart_movements__account_plan_months') }}
    group by month, plan_code

),

movements as (

    select
        month,
        plan_code,
        sum(mrr_change_usd) filter (where movement_type in ('opening_balance', 'new', 'reactivation')) as gained_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'plan_change_in') as plan_change_in_usd,
        sum(mrr_change_usd) filter (where movement_type = 'plan_change_out') as plan_change_out_usd,
        sum(mrr_change_usd) filter (where movement_type in ('expansion', 'contraction')) as seat_and_price_usd,
        sum(mrr_change_usd) filter (where movement_type = 'churn') as churned_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type in ('fx', 'unattributed')) as other_mrr_usd
    from {{ ref('mart_movements__mrr_movements_by_plan') }}
    group by month, plan_code

)

select
    months.month,
    plans.plan_code,
    cast(coalesce(balances.opening_mrr_usd, 0) as decimal(18, 2)) as opening_mrr_usd,
    cast(coalesce(movements.gained_mrr_usd, 0) as decimal(18, 2)) as gained_mrr_usd,
    cast(coalesce(movements.plan_change_in_usd, 0) as decimal(18, 2)) as plan_change_in_usd,
    cast(coalesce(movements.plan_change_out_usd, 0) as decimal(18, 2)) as plan_change_out_usd,
    cast(coalesce(movements.seat_and_price_usd, 0) as decimal(18, 2)) as seat_and_price_usd,
    cast(coalesce(movements.churned_mrr_usd, 0) as decimal(18, 2)) as churned_mrr_usd,
    cast(coalesce(movements.other_mrr_usd, 0) as decimal(18, 2)) as other_mrr_usd,
    cast(coalesce(balances.closing_mrr_usd, 0) as decimal(18, 2)) as closing_mrr_usd
from months
cross join plans
left join balances on balances.month = months.month and balances.plan_code = plans.plan_code
left join movements on movements.month = months.month and movements.plan_code = plans.plan_code
