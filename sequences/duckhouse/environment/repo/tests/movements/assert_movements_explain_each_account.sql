-- ADR 0010: an account's movements in a month add up to its closing MRR minus its opening MRR, in the
-- account view and in the plan view alike. Returns each account and month whose movements do not.
with balances as (

    select month, account_id, closing_mrr_usd - opening_mrr_usd as change_usd
    from {{ ref('mart_movements__account_months') }}

),

accounts as (

    select month, account_id, sum(mrr_change_usd) as moved_usd
    from {{ ref('mart_movements__mrr_movements') }}
    group by month, account_id

),

plans as (

    select month, account_id, sum(mrr_change_usd) as moved_usd
    from {{ ref('mart_movements__mrr_movements_by_plan') }}
    group by month, account_id

)

select
    balances.month,
    balances.account_id,
    balances.change_usd,
    coalesce(accounts.moved_usd, 0) as account_view_usd,
    coalesce(plans.moved_usd, 0) as plan_view_usd
from balances
left join accounts on accounts.month = balances.month and accounts.account_id = balances.account_id
left join plans on plans.month = balances.month and plans.account_id = balances.account_id
where balances.change_usd <> coalesce(accounts.moved_usd, 0)
   or balances.change_usd <> coalesce(plans.moved_usd, 0)
