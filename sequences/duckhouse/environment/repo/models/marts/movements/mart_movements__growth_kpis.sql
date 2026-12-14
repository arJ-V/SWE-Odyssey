-- Finance's growth page, one row per month (ADR 0010): MRR and ARR at the close of the month, net new
-- MRR and the quick ratio, paying accounts and the average MRR per account, logo and revenue churn, and
-- three-month net and gross revenue retention.
with bridge as (

    select * from {{ ref('mart_movements__mrr_bridge') }}

),

logos as (

    select month, closing_logos, logo_churn_rate from {{ ref('mart_movements__logo_bridge') }}

),

paying as (

    select
        month,
        count(*) filter (where closing_mrr_usd > 0 and account_id <> 'UNMAPPED') as paying_accounts,
        sum(closing_mrr_usd) filter (where account_id <> 'UNMAPPED') as attributed_mrr_usd
    from {{ ref('mart_movements__account_months') }}
    group by month

),

retention as (

    select month, net_revenue_retention, gross_revenue_retention
    from {{ ref('mart_movements__net_retention') }}
    where window_months = 3

)

select
    bridge.month,
    bridge.closing_mrr_usd,
    cast(12 * bridge.closing_mrr_usd as decimal(18, 2)) as closing_arr_usd,
    bridge.net_new_mrr_usd,
    cast(round(
        (bridge.new_mrr_usd + bridge.reactivation_mrr_usd + bridge.expansion_mrr_usd)
        / nullif(-(bridge.churned_mrr_usd + bridge.contraction_mrr_usd), 0),
        2) as double) as quick_ratio,
    cast(coalesce(paying.paying_accounts, 0) as bigint) as paying_accounts,
    cast(paying.attributed_mrr_usd / nullif(paying.paying_accounts, 0) as decimal(18, 2)) as average_account_mrr_usd,
    cast(coalesce(logos.closing_logos, 0) as bigint) as paying_logos,
    logos.logo_churn_rate,
    cast(round(-bridge.churned_mrr_usd / nullif(bridge.opening_mrr_usd, 0), 4) as double) as revenue_churn_rate,
    retention.net_revenue_retention as net_revenue_retention_3m,
    retention.gross_revenue_retention as gross_revenue_retention_3m
from bridge
left join logos on logos.month = bridge.month
left join paying on paying.month = bridge.month
left join retention on retention.month = bridge.month
