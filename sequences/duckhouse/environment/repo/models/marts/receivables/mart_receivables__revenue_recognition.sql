-- Billed against earned revenue per month (ADR 0011), for the close pack: the deferred revenue
-- roll-forward added up, with the month's change in deferred revenue. Billed is every revenue line
-- invoiced in the month (int_revenue__lines); earned is what the service periods gave the month.
with months as (

    select month, is_closed from {{ ref('int_movements__months') }}

),

deferred as (

    select
        month,
        sum(opening_deferred_usd) as opening_deferred_usd,
        sum(billed_usd) as billed_usd,
        sum(recognized_usd) as recognized_usd,
        sum(closing_deferred_usd) as closing_deferred_usd
    from {{ ref('mart_receivables__deferred_revenue') }}
    group by month

)

select
    months.month,
    months.is_closed,
    cast(coalesce(deferred.opening_deferred_usd, 0) as decimal(18, 2)) as opening_deferred_usd,
    cast(coalesce(deferred.billed_usd, 0) as decimal(18, 2)) as billed_usd,
    cast(coalesce(deferred.recognized_usd, 0) as decimal(18, 2)) as recognized_usd,
    cast(coalesce(deferred.closing_deferred_usd, 0) as decimal(18, 2)) as closing_deferred_usd,
    cast(coalesce(deferred.closing_deferred_usd, 0) - coalesce(deferred.opening_deferred_usd, 0) as decimal(18, 2))
        as deferred_change_usd
from months
left join deferred on deferred.month = months.month
