-- One row per account that ever had MRR (ADR 0010): when it started and last paid, its peak and current
-- MRR, the MRR it brought over its months, how many times it churned and came back, and where it stands
-- in the latest reporting month.
with balances as (

    select * from {{ ref('mart_movements__account_months') }}

),

movements as (

    select account_id, movement_type, count(*) as n
    from {{ ref('mart_movements__mrr_movements') }}
    group by account_id, movement_type

),

latest as (

    select max(month) as month from {{ ref('int_movements__months') }}

),

summary as (

    select
        account_id,
        min(first_mrr_month) as first_mrr_month,
        max(month) filter (where closing_mrr_usd > 0) as last_mrr_month,
        count(*) filter (where closing_mrr_usd > 0) as months_paid,
        max(closing_mrr_usd) as peak_mrr_usd,
        sum(closing_mrr_usd) as lifetime_mrr_usd,
        max(closing_mrr_usd) filter (where month = (select month from latest)) as current_mrr_usd
    from balances
    group by account_id

)

select
    summary.account_id,
    cast(summary.first_mrr_month as date) as first_mrr_month,
    cast(summary.last_mrr_month as date) as last_mrr_month,
    cast(summary.months_paid as bigint) as months_paid,
    cast(summary.peak_mrr_usd as decimal(18, 2)) as peak_mrr_usd,
    cast(coalesce(summary.current_mrr_usd, 0) as decimal(18, 2)) as current_mrr_usd,
    cast(summary.lifetime_mrr_usd as decimal(18, 2)) as lifetime_mrr_usd,
    cast(coalesce(churns.n, 0) as bigint) as churns,
    cast(coalesce(reactivations.n, 0) as bigint) as reactivations,
    case
        when summary.account_id = 'UNMAPPED' then 'unattributed'
        when coalesce(summary.current_mrr_usd, 0) > 0 and coalesce(reactivations.n, 0) > 0 then 'reactivated'
        when coalesce(summary.current_mrr_usd, 0) > 0 then 'paying'
        else 'churned'
    end as lifecycle_state
from summary
left join movements as churns on churns.account_id = summary.account_id and churns.movement_type = 'churn'
left join movements as reactivations
    on reactivations.account_id = summary.account_id and reactivations.movement_type = 'reactivation'
