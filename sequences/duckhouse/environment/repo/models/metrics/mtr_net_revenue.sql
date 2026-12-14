-- Metric net_revenue: finance's monthly net revenue per account (closed months as signed).
select
    month as period_start,
    account_id,
    cast(sum(net_revenue_usd) as decimal(18, 2)) as value
from {{ ref('mart_finance__revenue_monthly') }}
where {{ dh_metric_filters('net_revenue') }}
group by month, account_id
