-- The subscription billing behind unattributed MRR (ADR 0010): per month, each Tallybird customer whose
-- subscription lines no account owns (the crosswalk names none today), with what it billed. Finance works
-- this list down with sales operations; every customer on it is MRR the movements cannot give an account.
with billed as (

    select
        month,
        customer_ref,
        min(currency) as currency,
        sum(subscription_lines) as subscription_lines,
        sum(billed_usd) as billed_usd
    from {{ ref('int_movements__billed_subscriptions') }}
    where account_id = 'UNMAPPED'
    group by month, customer_ref

),

months as (

    select month from {{ ref('int_movements__months') }}

)

select
    cast(billed.month as date) as month,
    billed.customer_ref,
    billed.currency,
    cast(billed.subscription_lines as bigint) as subscription_lines,
    cast(billed.billed_usd as decimal(18, 2)) as billed_usd,
    cast(count(*) over (partition by billed.customer_ref order by billed.month) as bigint) as months_unattributed
from billed
join months on months.month = billed.month
