-- MRR movements by account owner (ADR 0010), for sales operations: each account's movements under the
-- owner the account history names at the month's end (ADR 0006), with the owner's book at the month's
-- opening and closing. An account without an owner then falls under 'unowned'.
with balances as (

    select month, account_id, opening_mrr_usd, closing_mrr_usd from {{ ref('mart_movements__account_months') }}

),

movements as (

    select month, account_id, movement_type, mrr_change_usd from {{ ref('mart_movements__mrr_movements') }}

),

owners as (

    select month, account_id, owner_email from {{ ref('mart_movements__account_status_months') }}

),

books as (

    select
        balances.month,
        coalesce(owners.owner_email, 'unowned') as owner_email,
        sum(balances.opening_mrr_usd) as opening_mrr_usd,
        sum(balances.closing_mrr_usd) as closing_mrr_usd,
        count(*) filter (where balances.closing_mrr_usd > 0) as paying_accounts
    from balances
    left join owners on owners.account_id = balances.account_id and owners.month = balances.month
    group by balances.month, coalesce(owners.owner_email, 'unowned')

),

moved as (

    select
        movements.month,
        coalesce(owners.owner_email, 'unowned') as owner_email,
        sum(movements.mrr_change_usd) filter (where movements.movement_type in ('new', 'reactivation')) as won_mrr_usd,
        sum(movements.mrr_change_usd) filter (where movements.movement_type = 'expansion') as expansion_mrr_usd,
        sum(movements.mrr_change_usd) filter (where movements.movement_type = 'contraction') as contraction_mrr_usd,
        sum(movements.mrr_change_usd) filter (where movements.movement_type = 'churn') as churned_mrr_usd
    from movements
    left join owners on owners.account_id = movements.account_id and owners.month = movements.month
    group by movements.month, coalesce(owners.owner_email, 'unowned')

)

select
    cast(books.month as date) as month,
    books.owner_email,
    cast(books.paying_accounts as bigint) as paying_accounts,
    cast(books.opening_mrr_usd as decimal(18, 2)) as opening_mrr_usd,
    cast(coalesce(moved.won_mrr_usd, 0) as decimal(18, 2)) as won_mrr_usd,
    cast(coalesce(moved.expansion_mrr_usd, 0) as decimal(18, 2)) as expansion_mrr_usd,
    cast(coalesce(moved.contraction_mrr_usd, 0) as decimal(18, 2)) as contraction_mrr_usd,
    cast(coalesce(moved.churned_mrr_usd, 0) as decimal(18, 2)) as churned_mrr_usd,
    cast(books.closing_mrr_usd as decimal(18, 2)) as closing_mrr_usd
from books
left join moved on moved.month = books.month and moved.owner_email = books.owner_email
