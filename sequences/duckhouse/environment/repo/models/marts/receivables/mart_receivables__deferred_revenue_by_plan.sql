-- Deferred revenue per plan and month (ADR 0011): the deferred revenue roll-forward of each of our plans
-- (seeds/plan_catalog.csv), as the lines name them; lines that name no plan (prorations and other one-off
-- charges) are under `none`.
with recognition as (

    select * from {{ ref('int_deferred__recognition') }}

)

select
    month,
    plan_code,
    cast(count(distinct account_id) as bigint) as accounts,
    cast(sum(opening_deferred_usd) as decimal(18, 2)) as opening_deferred_usd,
    cast(sum(billed_usd) as decimal(18, 2)) as billed_usd,
    cast(sum(recognized_usd) as decimal(18, 2)) as recognized_usd,
    cast(sum(closing_deferred_usd) as decimal(18, 2)) as closing_deferred_usd
from recognition
group by month, plan_code
