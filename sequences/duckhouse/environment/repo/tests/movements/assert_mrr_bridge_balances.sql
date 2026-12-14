-- ADR 0010: each month's MRR bridge balances. Opening MRR plus every movement is closing MRR, to the cent;
-- opening MRR is the month before's closing MRR; and closing MRR is the basis's total for the month.
-- Returns each month that does not.
with bridge as (

    select * from {{ ref('mart_movements__mrr_bridge') }}

),

basis as (

    select month, sum(mrr_usd) as basis_mrr_usd from {{ ref('mart_movements__mrr_basis') }} group by month

)

select
    bridge.month,
    bridge.opening_mrr_usd,
    bridge.closing_mrr_usd,
    lag(bridge.closing_mrr_usd) over (order by bridge.month) as previous_closing_mrr_usd,
    coalesce(basis.basis_mrr_usd, 0) as basis_mrr_usd
from bridge
left join basis on basis.month = bridge.month
qualify bridge.opening_mrr_usd + bridge.opening_balance_usd + bridge.net_new_mrr_usd + bridge.fx_mrr_usd
        + bridge.unattributed_mrr_usd <> bridge.closing_mrr_usd
     or bridge.closing_mrr_usd <> coalesce(basis.basis_mrr_usd, 0)
     or bridge.opening_mrr_usd <> coalesce(lag(bridge.closing_mrr_usd) over (order by bridge.month), 0)
