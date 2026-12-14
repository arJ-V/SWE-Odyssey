-- Net revenue as we compute it today, per month and account: invoice lines less credits.
with months as (

    select month from {{ ref('int_calendar__months') }}

),

lines as (

    select month, account_id, amount_usd from {{ ref('int_revenue__lines') }}

),

credits as (

    select month, account_id, amount_usd from {{ ref('int_revenue__credits') }}

),

amounts as (

    select * from lines
    union all
    select * from credits

)

select
    amounts.month,
    amounts.account_id,
    cast(sum(amounts.amount_usd) as decimal(18, 2)) as net_revenue_usd
from amounts
join months on months.month = amounts.month
group by amounts.month, amounts.account_id
