-- Movements of the months finance has closed (ADR 0010), as the bridge reports them, with the day each
-- was closed: what the close pack's growth page shows. The MRR of a closed month is the basis's for it,
-- so the page moves only when the basis does.
with months as (

    select month, closed_on from {{ ref('int_movements__months') }} where is_closed

),

movements as (

    select month, movement_type, count(distinct account_id) as accounts, sum(mrr_change_usd) as mrr_change_usd
    from {{ ref('mart_movements__mrr_movements') }}
    group by month, movement_type

)

select
    cast(months.month as date) as month,
    months.closed_on,
    movements.movement_type,
    cast(movements.accounts as bigint) as accounts,
    cast(movements.mrr_change_usd as decimal(18, 2)) as mrr_change_usd
from months
join movements on movements.month = months.month
