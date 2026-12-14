-- MRR per account and month with the month before it: the opening and closing balances every movement
-- is classified from (ADR 0010). One row per account and month from the account's first month with MRR
-- to the last reporting month, so a month without MRR after one with it (a churn) is a row too.
with months as (

    select month, previous_month, month_index, is_first_month from {{ ref('int_movements__months') }}

),

basis as (

    select month, account_id, sum(mrr_usd) as closing_mrr_usd
    from {{ ref('mart_movements__mrr_basis') }}
    group by month, account_id

),

firsts as (

    select account_id, min(month) as first_mrr_month from basis group by account_id

),

spine as (

    select months.month, months.previous_month, months.month_index, months.is_first_month, firsts.account_id,
        firsts.first_mrr_month
    from firsts
    join months on months.month >= firsts.first_mrr_month

)

select
    spine.month,
    spine.account_id,
    spine.month_index,
    spine.is_first_month,
    spine.first_mrr_month,
    cast(coalesce(previous.closing_mrr_usd, 0) as decimal(18, 2)) as opening_mrr_usd,
    cast(coalesce(current.closing_mrr_usd, 0) as decimal(18, 2)) as closing_mrr_usd,
    -- Whether the account had MRR in an earlier month: what tells a reactivation from a new customer.
    spine.first_mrr_month < spine.month as had_mrr_before
from spine
left join basis as current on current.account_id = spine.account_id and current.month = spine.month
left join basis as previous on previous.account_id = spine.account_id and previous.month = spine.previous_month
