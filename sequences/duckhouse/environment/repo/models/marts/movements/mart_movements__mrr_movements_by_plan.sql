-- MRR movements per account, plan and month (ADR 0010): the account's movements as each of its plans saw
-- them. An account that is new, reactivated or churned moves every plan it has with that type; otherwise a
-- plan the account took up this month is plan_change_in, one it gave up plan_change_out, and a plan it
-- kept moves by fx, expansion and contraction as in mart_movements__mrr_movements. Per account and month
-- the plans' changes add up to the account's change; the split between fx, expansion and contraction can
-- differ from the account view by the cent of rounding each plan carries.
with plans as (

    select * from {{ ref('mart_movements__account_plan_months') }}

),

accounts as (

    select month, account_id, is_first_month, had_mrr_before, opening_mrr_usd, closing_mrr_usd
    from {{ ref('mart_movements__account_months') }}

),

currencies as (

    select account_id, currency from {{ ref('int_movements__account_currencies') }}

),

rates as (

    select month, currency, usd_per_unit, previous_usd_per_unit from {{ ref('int_movements__fx_changes') }}

),

measured as (

    select
        plans.month,
        plans.account_id,
        plans.plan_code,
        plans.closing_mrr_usd - plans.opening_mrr_usd as change_usd,
        case
            when accounts.is_first_month then 'opening_balance'
            when plans.account_id = 'UNMAPPED' then 'unattributed'
            when accounts.opening_mrr_usd <= 0 and accounts.closing_mrr_usd > 0 and accounts.had_mrr_before then 'reactivation'
            when accounts.opening_mrr_usd <= 0 and accounts.closing_mrr_usd > 0 then 'new'
            when accounts.opening_mrr_usd > 0 and accounts.closing_mrr_usd <= 0 then 'churn'
            when plans.opening_mrr_usd = 0 then 'plan_change_in'
            when plans.closing_mrr_usd = 0 then 'plan_change_out'
            else 'change'
        end as kind,
        case
            when currencies.currency is null or currencies.currency = 'USD' then cast(0 as decimal(18, 2))
            when rates.previous_usd_per_unit is null or rates.previous_usd_per_unit = 0 then cast(0 as decimal(18, 2))
            else cast(round(
                plans.opening_mrr_usd / rates.previous_usd_per_unit * (rates.usd_per_unit - rates.previous_usd_per_unit),
                2) as decimal(18, 2))
        end as revaluation_usd
    from plans
    join accounts on accounts.account_id = plans.account_id and accounts.month = plans.month
    left join currencies on currencies.account_id = plans.account_id
    left join rates on rates.month = plans.month and rates.currency = currencies.currency

),

split as (

    select
        *,
        case
            when kind <> 'change' then cast(0 as decimal(18, 2))
            when abs(change_usd - revaluation_usd) <= 0.02 and revaluation_usd <> 0 then change_usd
            else revaluation_usd
        end as fx_usd
    from measured

),

movements as (

    select month, account_id, plan_code, kind as movement_type, change_usd as mrr_change_usd
    from split where kind <> 'change'
    union all
    select month, account_id, plan_code, 'fx' as movement_type, fx_usd as mrr_change_usd
    from split where kind = 'change'
    union all
    select
        month,
        account_id,
        plan_code,
        case when change_usd - fx_usd > 0 then 'expansion' else 'contraction' end as movement_type,
        change_usd - fx_usd as mrr_change_usd
    from split where kind = 'change'

)

select
    cast(month as date) as month,
    account_id,
    plan_code,
    movement_type,
    cast(mrr_change_usd as decimal(18, 2)) as mrr_change_usd
from movements
where mrr_change_usd <> 0
