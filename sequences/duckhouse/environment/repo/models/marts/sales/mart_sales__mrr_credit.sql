-- Which owner each MRR movement is credited to (ADR 0010's movements, mart_movements__mrr_movements): the
-- owner holding the account at the instant the month's MRR is measured (mart_sales__ownership_periods). A
-- movement on an account nobody held then is credited to `house`. Only what a seller moves is credited:
-- new, reactivation, expansion, contraction and churn; FX, unattributed billing and opening balances are not.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}

),

movements as (

    select month, account_id, movement_type, mrr_change_usd
    from {{ ref('mart_movements__mrr_movements') }}
    where movement_type in ('new', 'reactivation', 'expansion', 'contraction', 'churn')

),

holders as (

    select months.month, periods.account_id, periods.owner_email
    from months
    join {{ ref('mart_sales__ownership_periods') }} as periods
        on periods.valid_from < months.measured_at_utc
        and months.measured_at_utc <= periods.valid_to

)

select
    movements.month,
    date_trunc('quarter', movements.month)::date as quarter_start,
    movements.account_id,
    movements.movement_type,
    coalesce(holders.owner_email, 'house') as credited_owner_email,
    movements.mrr_change_usd
from movements
left join holders on holders.month = movements.month and holders.account_id = movements.account_id
