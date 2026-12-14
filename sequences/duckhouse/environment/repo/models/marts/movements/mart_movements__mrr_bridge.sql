-- The MRR bridge finance shows every month (ADR 0010): opening MRR, each movement type, closing MRR.
-- Opening plus the movements is closing, to the cent (tests/movements/assert_mrr_bridge_balances.sql), and
-- closing is the basis's total for the month.
with months as (

    select month from {{ ref('int_movements__months') }}

),

balances as (

    select month, sum(opening_mrr_usd) as opening_mrr_usd, sum(closing_mrr_usd) as closing_mrr_usd
    from {{ ref('mart_movements__account_months') }}
    group by month

),

movements as (

    select
        month,
        sum(mrr_change_usd) filter (where movement_type = 'opening_balance') as opening_balance_usd,
        sum(mrr_change_usd) filter (where movement_type = 'new') as new_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'reactivation') as reactivation_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'expansion') as expansion_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'contraction') as contraction_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'churn') as churned_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'fx') as fx_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'unattributed') as unattributed_mrr_usd
    from {{ ref('mart_movements__mrr_movements') }}
    group by month

)

select
    months.month,
    cast(coalesce(balances.opening_mrr_usd, 0) as decimal(18, 2)) as opening_mrr_usd,
    cast(coalesce(movements.opening_balance_usd, 0) as decimal(18, 2)) as opening_balance_usd,
    cast(coalesce(movements.new_mrr_usd, 0) as decimal(18, 2)) as new_mrr_usd,
    cast(coalesce(movements.reactivation_mrr_usd, 0) as decimal(18, 2)) as reactivation_mrr_usd,
    cast(coalesce(movements.expansion_mrr_usd, 0) as decimal(18, 2)) as expansion_mrr_usd,
    cast(coalesce(movements.contraction_mrr_usd, 0) as decimal(18, 2)) as contraction_mrr_usd,
    cast(coalesce(movements.churned_mrr_usd, 0) as decimal(18, 2)) as churned_mrr_usd,
    cast(coalesce(movements.fx_mrr_usd, 0) as decimal(18, 2)) as fx_mrr_usd,
    cast(coalesce(movements.unattributed_mrr_usd, 0) as decimal(18, 2)) as unattributed_mrr_usd,
    cast(
        coalesce(movements.new_mrr_usd, 0) + coalesce(movements.reactivation_mrr_usd, 0)
        + coalesce(movements.expansion_mrr_usd, 0) + coalesce(movements.contraction_mrr_usd, 0)
        + coalesce(movements.churned_mrr_usd, 0)
        as decimal(18, 2)
    ) as net_new_mrr_usd,
    cast(coalesce(balances.closing_mrr_usd, 0) as decimal(18, 2)) as closing_mrr_usd
from months
left join balances on balances.month = months.month
left join movements on movements.month = months.month
