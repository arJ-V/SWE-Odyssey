-- Movements over the trailing three months (ADR 0010), for the board, where one month's billing noise
-- should not read as a trend: each movement type summed over the month and the two before it, against
-- MRR at the opening of the first of them. A month with fewer than two months before it sums what there is
-- and says so (months_in_window).
with bridge as (

    select
        *,
        row_number() over (order by month) as n
    from {{ ref('mart_movements__mrr_bridge') }}

),

windows as (

    select
        latest.month,
        count(*) as months_in_window,
        min(earlier.month) as window_start,
        sum(earlier.new_mrr_usd) as new_mrr_usd,
        sum(earlier.reactivation_mrr_usd) as reactivation_mrr_usd,
        sum(earlier.expansion_mrr_usd) as expansion_mrr_usd,
        sum(earlier.contraction_mrr_usd) as contraction_mrr_usd,
        sum(earlier.churned_mrr_usd) as churned_mrr_usd,
        sum(earlier.net_new_mrr_usd) as net_new_mrr_usd
    from bridge as latest
    join bridge as earlier on earlier.n between latest.n - 2 and latest.n
    group by latest.month

)

select
    cast(windows.month as date) as month,
    cast(windows.window_start as date) as window_start,
    cast(windows.months_in_window as integer) as months_in_window,
    cast(starts.opening_mrr_usd + starts.opening_balance_usd as decimal(18, 2)) as window_opening_mrr_usd,
    cast(windows.new_mrr_usd as decimal(18, 2)) as new_mrr_usd,
    cast(windows.reactivation_mrr_usd as decimal(18, 2)) as reactivation_mrr_usd,
    cast(windows.expansion_mrr_usd as decimal(18, 2)) as expansion_mrr_usd,
    cast(windows.contraction_mrr_usd as decimal(18, 2)) as contraction_mrr_usd,
    cast(windows.churned_mrr_usd as decimal(18, 2)) as churned_mrr_usd,
    cast(windows.net_new_mrr_usd as decimal(18, 2)) as net_new_mrr_usd,
    cast(round(
        (windows.new_mrr_usd + windows.reactivation_mrr_usd + windows.expansion_mrr_usd)
        / nullif(-(windows.churned_mrr_usd + windows.contraction_mrr_usd), 0),
        2) as double) as quick_ratio
from windows
join bridge as starts on starts.month = windows.window_start
