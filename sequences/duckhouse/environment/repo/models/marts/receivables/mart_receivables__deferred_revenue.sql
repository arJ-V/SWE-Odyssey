-- Deferred revenue per account and month (ADR 0011): billed revenue not yet earned at the month's start,
-- what was billed in the month, what was earned in it, and what is still deferred at the instant the month
-- is measured at. closing = opening + billed - recognized, to the cent; each month opens where the one
-- before closed. Revenue lines are int_revenue__lines', earned evenly over their invoice's service period.
with recognition as (

    select * from {{ ref('int_deferred__recognition') }}

)

select
    month,
    account_id,
    cast(sum(opening_deferred_usd) as decimal(18, 2)) as opening_deferred_usd,
    cast(sum(billed_usd) as decimal(18, 2)) as billed_usd,
    cast(sum(recognized_usd) as decimal(18, 2)) as recognized_usd,
    cast(sum(closing_deferred_usd) as decimal(18, 2)) as closing_deferred_usd
from recognition
group by month, account_id
