-- ADR 0011: deferred revenue bills exactly the revenue lines. In every reporting month, what the deferred
-- revenue roll-forward bills is what int_revenue__lines holds for the month, account by account. Returns
-- each account and month where they differ.
with billed as (

    select month, account_id, sum(billed_usd) as billed_usd
    from {{ ref('mart_receivables__deferred_revenue') }}
    group by month, account_id

),

lines as (

    select lines.month, lines.account_id, sum(lines.amount_usd) as amount_usd
    from {{ ref('int_revenue__lines') }} as lines
    join {{ ref('int_movements__months') }} as months on months.month = lines.month
    group by lines.month, lines.account_id

)

select
    coalesce(billed.month, lines.month) as month,
    coalesce(billed.account_id, lines.account_id) as account_id,
    billed.billed_usd,
    lines.amount_usd
from billed
full outer join lines on lines.month = billed.month and lines.account_id = billed.account_id
where coalesce(billed.billed_usd, 0) <> coalesce(lines.amount_usd, 0)
