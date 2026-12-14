-- The month's largest movements (ADR 0010): for each month, the ten accounts with the largest rise and
-- the ten with the largest fall in MRR, net of the currency effect, for finance's monthly commentary.
with movements as (

    select month, account_id, sum(mrr_change_usd) as change_usd
    from {{ ref('mart_movements__mrr_movements') }}
    where movement_type not in ('opening_balance', 'fx', 'unattributed')
    group by month, account_id

),

ranked as (

    select
        month,
        account_id,
        change_usd,
        case when change_usd > 0 then 'rise' else 'fall' end as direction,
        row_number() over (
            partition by month, change_usd > 0 order by abs(change_usd) desc, account_id
        ) as mover_rank
    from movements
    where change_usd <> 0

),

accounts as (

    select account_id, account_name, segment from {{ ref('dim_accounts') }}

)

select
    cast(ranked.month as date) as month,
    ranked.direction,
    cast(ranked.mover_rank as integer) as mover_rank,
    ranked.account_id,
    accounts.account_name,
    accounts.segment,
    cast(ranked.change_usd as decimal(18, 2)) as mrr_change_usd
from ranked
left join accounts on accounts.account_id = ranked.account_id
where ranked.mover_rank <= 10
