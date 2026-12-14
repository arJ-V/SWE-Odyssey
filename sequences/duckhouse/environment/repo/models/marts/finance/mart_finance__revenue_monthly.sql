-- Finance's monthly net revenue per account (ADR 0005): closed months as finance signed them, open
-- months as computed today, and the adjustments booked into the first open month.
with months as (

    select * from {{ ref('int_calendar__months') }}

),

signed as (

    select month, account_id, 'signed' as line_source, net_revenue_usd
    from {{ ref('int_revenue__close') }}

),

computed as (

    select computed.month, computed.account_id, 'computed' as line_source, computed.net_revenue_usd
    from {{ ref('int_revenue__computed_monthly') }} as computed
    join months on months.month = computed.month and not months.is_closed

),

adjustments as (

    select month, account_id, line_source, net_revenue_usd
    from {{ ref('int_revenue__adjustments') }}

),

lines as (

    select * from signed
    union all
    select * from computed
    union all
    select * from adjustments

)

select
    cast(month as date) as month,
    account_id,
    line_source,
    cast(net_revenue_usd as decimal(18, 2)) as net_revenue_usd
from lines
