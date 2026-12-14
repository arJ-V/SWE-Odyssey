-- Credit notes per account and month, as receivables apply them (ADR 0011): positive amounts that reduce
-- what the account owes, in the month they were issued. Receivables read credits only from
-- int_revenue__credits, revenue's credits, so a credit counts the same in revenue and in what is owed;
-- today those are the legacy rollup's (legacy_revenue_rollup.credits_usd, DATA-311).
with credits as (

    select month, account_id, amount_usd from {{ ref('int_revenue__credits') }}

)

select
    month,
    account_id,
    cast(-sum(amount_usd) as decimal(18, 2)) as credited_usd
from credits
group by month, account_id
