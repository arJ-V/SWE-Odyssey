-- The account list the product reads every night (exports/product_accounts.yml, ADR 0013): one row per
-- account the CRM holds, keyed as Siskin keys organizations (the account number without `RB-` and its
-- padding, docs/vendors/siskin.md), with the plans it pays for at the close of the latest month and
-- whether it is on credit hold, which shows a billing banner in the product. Our own accounts are sent too,
-- flagged, so the product can tell them apart.
with living as (

    select account_id, segment, is_internal from {{ ref('mart_exports__living_accounts') }}

),

latest as (

    select month from {{ ref('int_movements__months') }}
    qualify month = max(month) over ()

),

plans as (

    select
        plan_months.account_id,
        string_agg(plan_months.plan_code, ',' order by plan_months.plan_code) as plan_codes
    from {{ ref('mart_movements__account_plan_months') }} as plan_months
    join latest on latest.month = plan_months.month
    where plan_months.closing_mrr_usd > 0
    group by plan_months.account_id

),

holds as (

    select account_id from {{ ref('mart_receivables__credit_holds') }}

)

select
    cast(cast(substr(living.account_id, 4) as integer) as bigint) as org_id,
    living.account_id,
    living.segment,
    coalesce(plans.plan_codes, '') as plan_codes,
    plans.account_id is not null as is_paying,
    holds.account_id is not null as is_on_credit_hold,
    living.is_internal
from living
left join plans on plans.account_id = living.account_id
left join holds on holds.account_id = living.account_id
