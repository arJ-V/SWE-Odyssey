-- The board pack's monthly KPIs.
with months as (

    select month from {{ ref('int_calendar__months') }}

),

revenue as (

    select month, sum(net_revenue_usd) as net_revenue_usd
    from {{ ref('legacy_revenue_rollup') }}
    group by month

),

tickets as (

    select period_start as month, sum(value) as tickets_opened
    from {{ ref('mtr_tickets_opened') }}
    group by period_start

),

response as (

    select period_start as month, quantile_cont(value, 0.5) as first_response_p50_hours
    from {{ ref('mtr_first_response_hours') }}
    group by period_start

)

select
    months.month,
    cast(coalesce(revenue.net_revenue_usd, 0) as decimal(18, 2)) as net_revenue_usd,
    cast(coalesce(tickets.tickets_opened, 0) as bigint) as tickets_opened,
    round(response.first_response_p50_hours, 2) as first_response_p50_hours
from months
left join revenue on revenue.month = months.month
left join tickets on tickets.month = months.month
left join response on response.month = months.month
