-- ADR 0011: the aging and the roll-forward agree. For every account and month, the roll-forward's closing
-- balance is what the aging says is owed on invoices less every credit up to the month. Returns each
-- account and month where they differ.
with rollforward as (

    select month, account_id, closing_balance_usd from {{ ref('mart_receivables__ar_rollforward') }}

),

aging as (

    select month, account_id, outstanding_usd from {{ ref('mart_receivables__ar_aging') }}

),

months as (

    select month from {{ ref('int_movements__months') }}

),

credits as (

    select months.month, credits.account_id, sum(credits.credited_usd) as credited_to_date_usd
    from months
    join {{ ref('int_ar__credits') }} as credits on credits.month <= months.month
    group by months.month, credits.account_id

),

expected as (

    select
        coalesce(aging.month, credits.month) as month,
        coalesce(aging.account_id, credits.account_id) as account_id,
        coalesce(aging.outstanding_usd, 0) - coalesce(credits.credited_to_date_usd, 0) as expected_balance_usd
    from aging
    full outer join credits on credits.month = aging.month and credits.account_id = aging.account_id

)

select
    coalesce(expected.month, rollforward.month) as month,
    coalesce(expected.account_id, rollforward.account_id) as account_id,
    expected.expected_balance_usd,
    rollforward.closing_balance_usd
from expected
full outer join rollforward on rollforward.month = expected.month and rollforward.account_id = expected.account_id
where coalesce(expected.expected_balance_usd, 0) <> coalesce(rollforward.closing_balance_usd, 0)
