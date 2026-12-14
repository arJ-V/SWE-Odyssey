-- What finance signed for the closed months, per account.
with signed as (

    select month, account_id, net_revenue_usd from {{ ref('stg_finance_close__net_revenue') }}

),

months as (

    select month from {{ ref('int_calendar__months') }} where is_closed

)

select
    signed.month,
    signed.account_id,
    signed.net_revenue_usd
from signed
join months on months.month = signed.month
