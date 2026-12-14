-- Credit notes, as negative revenue by month and account.
select
    month,
    account_id,
    -credits_usd as amount_usd
from {{ ref('legacy_revenue_rollup') }}
where credits_usd <> 0
