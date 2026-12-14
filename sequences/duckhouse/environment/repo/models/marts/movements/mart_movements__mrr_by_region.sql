-- MRR movements by sales region (ADR 0010): each account's movements under the region of its country as
-- the CRM has it today (dim_accounts; regions from seeds/country_regions.csv). Countries rarely change,
-- so the region is not tracked over time. MRR no account owns falls under 'Unassigned'.
with movements as (

    select month, account_id, movement_type, mrr_change_usd from {{ ref('mart_movements__mrr_movements') }}

),

accounts as (

    select account_id, region from {{ ref('dim_accounts') }}

)

select
    movements.month,
    coalesce(accounts.region, 'Unassigned') as region,
    movements.movement_type,
    cast(count(distinct movements.account_id) as bigint) as accounts,
    cast(sum(movements.mrr_change_usd) as decimal(18, 2)) as mrr_change_usd
from movements
left join accounts on accounts.account_id = movements.account_id
group by movements.month, coalesce(accounts.region, 'Unassigned'), movements.movement_type
