-- The churn-risk backtest counts every paying account-month of the health history once, in its band, and no
-- account churns more often than it was scored. Returns each month and band that does not.
with history as (

    select month, health_band, count(*) as paying_accounts
    from {{ ref('mart_cs__health_monthly') }}
    where closing_mrr_usd > 0
    group by month, health_band

),

backtest as (

    select month, health_band, paying_accounts, churned_within_3m
    from {{ ref('mart_cs__churn_risk_backtest') }}

)

select
    coalesce(history.month, backtest.month) as month,
    coalesce(history.health_band, backtest.health_band) as health_band,
    history.paying_accounts as expected_accounts,
    backtest.paying_accounts,
    backtest.churned_within_3m
from history
full join backtest on backtest.month = history.month and backtest.health_band = history.health_band
where coalesce(history.paying_accounts, 0) <> coalesce(backtest.paying_accounts, 0)
   or backtest.churned_within_3m > backtest.paying_accounts
