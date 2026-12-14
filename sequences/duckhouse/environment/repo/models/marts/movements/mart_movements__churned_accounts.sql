-- Accounts whose MRR churned (ADR 0010), one row per account and month of churn: the MRR lost, the plan
-- it was on, how long it had paid, and why, from the account history at the month's end: the CRM closed
-- the account, or it stayed in the CRM and its subscription ended.
with months as (

    select month, previous_month from {{ ref('int_movements__months') }}

),

churn as (

    select movements.month, months.previous_month, movements.account_id, -movements.mrr_change_usd as lost_mrr_usd
    from {{ ref('mart_movements__mrr_movements') }} as movements
    join months on months.month = movements.month
    where movements.movement_type = 'churn'

),

last_plan as (

    select churn.month, churn.account_id, plans.plan_code
    from churn
    join {{ ref('mart_movements__mrr_basis') }} as plans
        on plans.account_id = churn.account_id and plans.month = churn.previous_month
    qualify row_number() over (partition by churn.month, churn.account_id order by plans.mrr_usd desc, plans.plan_code) = 1

),

tenure as (

    select churn.month, churn.account_id, count(*) filter (where balances.closing_mrr_usd > 0) as months_paid
    from churn
    join {{ ref('mart_movements__account_months') }} as balances
        on balances.account_id = churn.account_id and balances.month < churn.month
    group by churn.month, churn.account_id

),

status as (

    select month, account_id, status, segment, owner_email
    from {{ ref('mart_movements__account_status_months') }}

)

select
    cast(churn.month as date) as month,
    churn.account_id,
    cast(churn.lost_mrr_usd as decimal(18, 2)) as lost_mrr_usd,
    last_plan.plan_code as last_plan_code,
    cast(coalesce(tenure.months_paid, 0) as bigint) as months_paid,
    status.segment,
    status.owner_email,
    case status.status
        when 'deleted' then 'account_closed'
        else 'subscription_ended'
    end as churn_reason
from churn
left join last_plan on last_plan.month = churn.month and last_plan.account_id = churn.account_id
left join tenure on tenure.month = churn.month and tenure.account_id = churn.account_id
left join status on status.month = churn.month and status.account_id = churn.account_id
