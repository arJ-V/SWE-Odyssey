-- The MRR that revenue movements are computed from: one row per month, account and plan (ADR 0010).
-- Every movement model reads MRR from here and nowhere else, so the basis changes in one place.
--
-- MRR is not registered in the metric layer yet (docs/metrics/definitions.md), so the basis is the
-- subscription lines billed in the month, by the account the crosswalk names today: what finance reads
-- off its invoices. Once the metric is registered, the basis reads it (ADR 0004: a column named like a
-- registered metric is read from the metric's model). Like the metric, it leaves out our own accounts.
with months as (

    select month from {{ ref('int_movements__months') }}

),

billed as (

    select month, account_id, plan_code, billed_usd from {{ ref('int_movements__billed_subscriptions') }}

),

internal as (

    select account_id from {{ ref('dim_accounts') }} where is_internal

)

select
    billed.month,
    billed.account_id,
    billed.plan_code,
    cast(sum(billed.billed_usd) as decimal(18, 2)) as mrr_usd
from billed
join months on months.month = billed.month
where billed.account_id not in (select account_id from internal)
group by billed.month, billed.account_id, billed.plan_code
having sum(billed.billed_usd) <> 0
