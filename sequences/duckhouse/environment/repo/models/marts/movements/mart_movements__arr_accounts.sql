-- ARR per account and month: twelve times the month's closing MRR (ADR 0010), with the account's ARR band
-- for the board's customer counts. One row per account with MRR in the month.
with accounts as (

    select month, account_id, closing_mrr_usd
    from {{ ref('mart_movements__account_months') }}
    where closing_mrr_usd > 0

)

select
    month,
    account_id,
    cast(12 * closing_mrr_usd as decimal(18, 2)) as arr_usd,
    case
        when account_id = 'UNMAPPED' then 'unattributed'
        when 12 * closing_mrr_usd >= 50000 then '50k+'
        when 12 * closing_mrr_usd >= 10000 then '10k-50k'
        when 12 * closing_mrr_usd >= 1000 then '1k-10k'
        else 'under 1k'
    end as arr_band
from accounts
