-- MRR movements by sales segment (ADR 0010): each account's movements under the segment the account
-- history gave it at the month's end (ADR 0006), so a move between segments shows in the month it happened
-- and never restates earlier months. MRR no account owns, and accounts the history does not know, fall
-- under 'Unassigned'.
with movements as (

    select month, account_id, movement_type, mrr_change_usd from {{ ref('mart_movements__mrr_movements') }}

),

status as (

    select month, account_id, segment from {{ ref('mart_movements__account_status_months') }}

)

select
    movements.month,
    coalesce(status.segment, 'Unassigned') as segment,
    movements.movement_type,
    cast(count(distinct movements.account_id) as bigint) as accounts,
    cast(sum(movements.mrr_change_usd) as decimal(18, 2)) as mrr_change_usd
from movements
left join status on status.account_id = movements.account_id and status.month = movements.month
group by movements.month, coalesce(status.segment, 'Unassigned'), movements.movement_type
