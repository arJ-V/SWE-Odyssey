-- Plan transitions per month (ADR 0010): accounts that left one of our plans for another in the month,
-- from the plan they left to the plan they took, with the MRR they moved off and onto. An account that
-- left two plans or took two is counted once per pair, its MRR shared out by what each plan carried.
with moves as (

    select month, account_id, plan_code, movement_type, mrr_change_usd
    from {{ ref('mart_movements__mrr_movements_by_plan') }}
    where movement_type in ('plan_change_in', 'plan_change_out')

),

left_plans as (

    select
        month,
        account_id,
        plan_code as from_plan_code,
        -mrr_change_usd as left_mrr_usd,
        -mrr_change_usd / sum(-mrr_change_usd) over (partition by month, account_id) as left_share
    from moves
    where movement_type = 'plan_change_out'

),

taken_plans as (

    select
        month,
        account_id,
        plan_code as to_plan_code,
        mrr_change_usd as taken_mrr_usd,
        mrr_change_usd / sum(mrr_change_usd) over (partition by month, account_id) as taken_share
    from moves
    where movement_type = 'plan_change_in'

),

pairs as (

    select
        left_plans.month,
        left_plans.account_id,
        left_plans.from_plan_code,
        taken_plans.to_plan_code,
        left_plans.left_mrr_usd * taken_plans.taken_share as from_mrr_usd,
        taken_plans.taken_mrr_usd * left_plans.left_share as to_mrr_usd
    from left_plans
    join taken_plans on taken_plans.month = left_plans.month and taken_plans.account_id = left_plans.account_id

)

select
    cast(month as date) as month,
    from_plan_code,
    to_plan_code,
    cast(count(distinct account_id) as bigint) as accounts,
    cast(sum(from_mrr_usd) as decimal(18, 2)) as from_mrr_usd,
    cast(sum(to_mrr_usd) as decimal(18, 2)) as to_mrr_usd,
    cast(sum(to_mrr_usd) - sum(from_mrr_usd) as decimal(18, 2)) as mrr_change_usd
from pairs
group by month, from_plan_code, to_plan_code
