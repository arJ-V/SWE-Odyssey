-- Each owner's customers by health at the business date (mart_cs__health_scores, mart_cs__churn_risk): the
-- accounts they own today and how many are healthy, on watch and at risk, the MRR in each band, the accounts at
-- high churn risk and the MRR those carry. Accounts without an owner are under `unowned`. The monthly book
-- review starts here.
with health as (

    select account_id, coalesce(owner_email, 'unowned') as owner_email, health_band, health_score, current_mrr_usd
    from {{ ref('mart_cs__health_scores') }}

),

risk as (

    select account_id, risk_level, mrr_at_risk_usd from {{ ref('mart_cs__churn_risk') }}

)

select
    health.owner_email,
    count(*) as accounts,
    count(*) filter (where health.health_band = 'healthy') as healthy_accounts,
    count(*) filter (where health.health_band = 'watch') as watch_accounts,
    count(*) filter (where health.health_band = 'at_risk') as at_risk_accounts,
    cast(round(avg(health.health_score), 1) as decimal(5, 1)) as average_health_score,
    cast(sum(health.current_mrr_usd) as decimal(18, 2)) as owned_mrr_usd,
    cast(coalesce(sum(health.current_mrr_usd) filter (where health.health_band = 'healthy'), 0) as decimal(18, 2))
        as healthy_mrr_usd,
    cast(coalesce(sum(health.current_mrr_usd) filter (where health.health_band = 'watch'), 0) as decimal(18, 2))
        as watch_mrr_usd,
    cast(coalesce(sum(health.current_mrr_usd) filter (where health.health_band = 'at_risk'), 0) as decimal(18, 2))
        as at_risk_mrr_usd,
    count(*) filter (where risk.risk_level = 'high') as high_risk_accounts,
    cast(coalesce(sum(risk.mrr_at_risk_usd) filter (where risk.risk_level = 'high'), 0) as decimal(18, 2))
        as high_risk_mrr_usd
from health
left join risk on risk.account_id = health.account_id
group by health.owner_email
