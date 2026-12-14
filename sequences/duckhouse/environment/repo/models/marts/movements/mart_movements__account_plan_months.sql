-- MRR per account, plan and month with the month before it: what the plan view of movements is
-- classified from (ADR 0010). Plans are ours (seeds/plan_catalog.csv), as the basis carries them.
with months as (

    select month, previous_month from {{ ref('int_movements__months') }}

),

basis as (

    select month, account_id, plan_code, mrr_usd from {{ ref('mart_movements__mrr_basis') }}

),

pairs as (

    select account_id, plan_code, min(month) as first_month
    from basis
    group by account_id, plan_code

),

spine as (

    select months.month, months.previous_month, pairs.account_id, pairs.plan_code
    from pairs
    join months on months.month >= pairs.first_month

)

select
    spine.month,
    spine.account_id,
    spine.plan_code,
    cast(coalesce(previous.mrr_usd, 0) as decimal(18, 2)) as opening_mrr_usd,
    cast(coalesce(current.mrr_usd, 0) as decimal(18, 2)) as closing_mrr_usd
from spine
left join basis as current
    on current.account_id = spine.account_id and current.plan_code = spine.plan_code and current.month = spine.month
left join basis as previous
    on previous.account_id = spine.account_id and previous.plan_code = spine.plan_code
    and previous.month = spine.previous_month
where coalesce(previous.mrr_usd, 0) <> 0 or coalesce(current.mrr_usd, 0) <> 0
