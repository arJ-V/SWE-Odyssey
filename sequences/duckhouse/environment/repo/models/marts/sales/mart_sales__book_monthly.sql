-- Each owner's book per month: the accounts they held at the instant the month's MRR is measured
-- (int_movements__months; ownership periods, mart_sales__ownership_periods), how many of them were paying,
-- the book's MRR then (revenue movements' closing balances, ADR 0010) and its segment mix. Quota
-- attainment takes an owner's opening book from here.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}

),

held as (

    select months.month, periods.owner_email, periods.account_id
    from months
    join {{ ref('mart_sales__ownership_periods') }} as periods
        on periods.valid_from < months.measured_at_utc
        and months.measured_at_utc <= periods.valid_to

),

territory as (

    select months.month, history.account_id, history.segment
    from months
    join {{ ref('mart_sales__territory_history') }} as history
        on history.valid_from < months.measured_at_utc
        and months.measured_at_utc <= history.valid_to

),

balances as (

    select month, account_id, closing_mrr_usd from {{ ref('mart_movements__account_months') }}

)

select
    held.month,
    held.owner_email,
    count(*) as held_accounts,
    count(*) filter (where balances.closing_mrr_usd > 0) as paying_accounts,
    cast(coalesce(sum(balances.closing_mrr_usd), 0) as decimal(18, 2)) as book_mrr_usd,
    count(*) filter (where territory.segment = 'Enterprise') as enterprise_accounts,
    count(*) filter (where territory.segment = 'Mid-Market') as mid_market_accounts,
    count(*) filter (where territory.segment = 'SMB') as smb_accounts
from held
left join territory on territory.month = held.month and territory.account_id = held.account_id
left join balances on balances.month = held.month and balances.account_id = held.account_id
group by held.month, held.owner_email
