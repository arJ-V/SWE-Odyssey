-- Customer health at the business date: one row per account customer success looks after
-- (mart_cs__accounts), with its score (the components of mart_cs__health_components weighted by
-- int_cs__health_components), its band (int_cs__health_bands), the component dragging it down most, and the
-- signals an owner opens the account with. The health page and the account view read health from here; the
-- monthly history (mart_cs__health_monthly) scores the same components month by month.
with accounts as (

    select * from {{ ref('mart_cs__accounts') }}

),

components as (

    select * from {{ ref('mart_cs__health_components') }}

),

weights as (

    select component, weight, component_order from {{ ref('int_cs__health_components') }}

),

bands as (

    select * from {{ ref('int_cs__health_bands') }}

),

long as (

    select account_id, 'product' as component, product_score as score from components
    union all
    select account_id, 'billing', billing_score from components
    union all
    select account_id, 'payments', payments_score from components
    union all
    select account_id, 'support', support_score from components

),

weighted as (

    select
        long.account_id,
        sum(long.score * weights.weight) as health_score,
        -- The component that costs the score most: the largest weighted shortfall from 100.
        arg_max(long.component, (100 - long.score) * weights.weight) as primary_driver
    from long
    join weights on weights.component = long.component
    group by long.account_id

),

billing as (

    select account_id, current_mrr_usd, past_due_usd from {{ ref('mart_cs__billing_signals') }}

),

product as (

    select account_id, engagement_tier, event_trend from {{ ref('mart_cs__product_signals') }}

),

support as (

    select account_id, open_tickets, missed_targets_13w from {{ ref('mart_cs__support_signals') }}

),

business as (

    select business_date from {{ ref('int_calendar__business_date') }}

)

select
    accounts.account_id,
    accounts.account_name,
    accounts.segment,
    accounts.territory,
    accounts.owner_email,
    business.business_date as scored_on,
    cast(round(weighted.health_score, 1) as decimal(5, 1)) as health_score,
    bands.health_band,
    case when weighted.health_score >= 99.95 then 'none' else weighted.primary_driver end as primary_driver,
    components.product_score,
    components.billing_score,
    components.payments_score,
    components.support_score,
    product.engagement_tier,
    product.event_trend,
    billing.current_mrr_usd,
    billing.past_due_usd,
    support.open_tickets,
    support.missed_targets_13w
from accounts
cross join business
join weighted on weighted.account_id = accounts.account_id
join components on components.account_id = accounts.account_id
join bands on round(weighted.health_score, 1) >= bands.min_score and round(weighted.health_score, 1) < bands.max_score
left join billing on billing.account_id = accounts.account_id
left join product on product.account_id = accounts.account_id
left join support on support.account_id = accounts.account_id
