-- The ARR bridge by calendar quarter, for the board (ADR 0010): ARR at the quarter's opening (twelve
-- times the MRR closing the quarter before), each movement type summed over the quarter's months and
-- annualized, and ARR at the quarter's last reported month. A quarter in progress closes at its latest
-- month.
with bridge as (

    select
        *,
        cast(date_trunc('quarter', month) as date) as quarter_start
    from {{ ref('mart_movements__mrr_bridge') }}

),

quarters as (

    select
        quarter_start,
        min(month) as first_month,
        max(month) as last_month,
        count(*) as months_reported,
        sum(opening_balance_usd) as opening_balance_usd,
        sum(new_mrr_usd) as new_mrr_usd,
        sum(reactivation_mrr_usd) as reactivation_mrr_usd,
        sum(expansion_mrr_usd) as expansion_mrr_usd,
        sum(contraction_mrr_usd) as contraction_mrr_usd,
        sum(churned_mrr_usd) as churned_mrr_usd,
        sum(fx_mrr_usd) + sum(unattributed_mrr_usd) as other_mrr_usd
    from bridge
    group by quarter_start

)

select
    quarters.quarter_start,
    cast(quarters.months_reported as bigint) as months_reported,
    cast(12 * opening.opening_mrr_usd as decimal(18, 2)) as opening_arr_usd,
    cast(12 * quarters.opening_balance_usd as decimal(18, 2)) as opening_balance_arr_usd,
    cast(12 * quarters.new_mrr_usd as decimal(18, 2)) as new_arr_usd,
    cast(12 * quarters.reactivation_mrr_usd as decimal(18, 2)) as reactivation_arr_usd,
    cast(12 * quarters.expansion_mrr_usd as decimal(18, 2)) as expansion_arr_usd,
    cast(12 * quarters.contraction_mrr_usd as decimal(18, 2)) as contraction_arr_usd,
    cast(12 * quarters.churned_mrr_usd as decimal(18, 2)) as churned_arr_usd,
    cast(12 * quarters.other_mrr_usd as decimal(18, 2)) as other_arr_usd,
    cast(12 * closing.closing_mrr_usd as decimal(18, 2)) as closing_arr_usd
from quarters
join bridge as opening on opening.month = quarters.first_month
join bridge as closing on closing.month = quarters.last_month
