-- How well health foretold churn: for each month and health band (mart_cs__health_monthly), the paying
-- accounts in the band that month and how many of them churned in the three months after
-- (mart_movements__churned_accounts, ADR 0010), split by why: the CRM closed the account, or its
-- subscription ended. A month whose three following months are not all reported yet says so
-- (`months_observed`); its churn rate is to date. Customer success re-weighs the components
-- (int_cs__health_components) when at_risk stops churning more than healthy.
with monthly as (

    select month, account_id, health_band, band_order
    from {{ ref('mart_cs__health_monthly') }}
    where closing_mrr_usd > 0

),

months as (

    select month from {{ ref('int_movements__months') }}

),

observed as (

    select
        months.month,
        count(later.month) as months_observed
    from months
    left join months as later
        on later.month > months.month
        and later.month <= cast(months.month + interval 3 month as date)
    group by months.month

),

churned as (

    select month, account_id, churn_reason from {{ ref('mart_movements__churned_accounts') }}

),

outcomes as (

    select
        monthly.month,
        monthly.account_id,
        monthly.health_band,
        monthly.band_order,
        min(churned.month) as churned_in,
        arg_min(churned.churn_reason, churned.month) as churn_reason
    from monthly
    left join churned
        on churned.account_id = monthly.account_id
        and churned.month > monthly.month
        and churned.month <= cast(monthly.month + interval 3 month as date)
    group by monthly.month, monthly.account_id, monthly.health_band, monthly.band_order

)

select
    outcomes.month,
    outcomes.health_band,
    any_value(outcomes.band_order) as band_order,
    cast(any_value(observed.months_observed) as integer) as months_observed,
    count(*) as paying_accounts,
    count(outcomes.churned_in) as churned_within_3m,
    count(outcomes.churned_in) filter (where outcomes.churn_reason = 'account_closed') as churned_account_closed,
    count(outcomes.churned_in) filter (where outcomes.churn_reason <> 'account_closed') as churned_subscription_ended,
    round(count(outcomes.churned_in) / count(*), 4) as churn_rate_3m
from outcomes
join observed on observed.month = outcomes.month
group by outcomes.month, outcomes.health_band
