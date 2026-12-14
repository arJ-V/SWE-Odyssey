-- MRR movements per account and month (ADR 0010): how each account's MRR got from the month before to
-- this one, split into the movement types finance reports. Within a month the types add up to the
-- account's change, closing minus opening, to the cent.
--
--   opening_balance  the first reporting month opens the books with every account's MRR
--   new              no MRR last month and never before; reactivation: none last month, some earlier
--   churn            MRR last month, none this month
--   fx               an account billed in one foreign currency: its opening MRR revalued at this month's
--                    rate (rounding residuals of up to two cents included)
--   expansion        any other rise; contraction: any other fall
--   unattributed     MRR no account owns (UNMAPPED), whatever moved
with accounts as (

    select * from {{ ref('mart_movements__account_months') }}

),

currencies as (

    select account_id, currency from {{ ref('int_movements__account_currencies') }}

),

rates as (

    select month, currency, usd_per_unit, previous_usd_per_unit from {{ ref('int_movements__fx_changes') }}

),

measured as (

    select
        accounts.month,
        accounts.account_id,
        accounts.is_first_month,
        accounts.had_mrr_before,
        accounts.opening_mrr_usd,
        accounts.closing_mrr_usd,
        accounts.closing_mrr_usd - accounts.opening_mrr_usd as change_usd,
        case
            when currencies.currency is null or currencies.currency = 'USD' then cast(0 as decimal(18, 2))
            when rates.previous_usd_per_unit is null or rates.previous_usd_per_unit = 0 then cast(0 as decimal(18, 2))
            else cast(round(
                accounts.opening_mrr_usd / rates.previous_usd_per_unit * (rates.usd_per_unit - rates.previous_usd_per_unit),
                2) as decimal(18, 2))
        end as revaluation_usd
    from accounts
    left join currencies on currencies.account_id = accounts.account_id
    left join rates on rates.month = accounts.month and rates.currency = currencies.currency

),

typed as (

    select
        *,
        case
            when is_first_month then 'opening_balance'
            when account_id = 'UNMAPPED' then 'unattributed'
            when opening_mrr_usd <= 0 and closing_mrr_usd > 0 and had_mrr_before then 'reactivation'
            when opening_mrr_usd <= 0 and closing_mrr_usd > 0 then 'new'
            when opening_mrr_usd > 0 and closing_mrr_usd <= 0 then 'churn'
            else 'change'
        end as kind
    from measured

),

split as (

    select
        month,
        account_id,
        kind,
        change_usd,
        case
            when kind <> 'change' then cast(0 as decimal(18, 2))
            when abs(change_usd - revaluation_usd) <= 0.02 and revaluation_usd <> 0 then change_usd
            else revaluation_usd
        end as fx_usd
    from typed

),

movements as (

    select month, account_id, kind as movement_type, change_usd as mrr_change_usd
    from split where kind <> 'change'
    union all
    select month, account_id, 'fx' as movement_type, fx_usd as mrr_change_usd
    from split where kind = 'change'
    union all
    select
        month,
        account_id,
        case when change_usd - fx_usd > 0 then 'expansion' else 'contraction' end as movement_type,
        change_usd - fx_usd as mrr_change_usd
    from split where kind = 'change'

)

select
    cast(month as date) as month,
    account_id,
    movement_type,
    cast(mrr_change_usd as decimal(18, 2)) as mrr_change_usd
from movements
where mrr_change_usd <> 0
