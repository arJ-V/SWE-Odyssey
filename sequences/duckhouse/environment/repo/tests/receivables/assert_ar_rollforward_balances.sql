-- ADR 0011: each account's receivables roll-forward balances. Opening plus invoiced less collected and
-- credited is closing, to the cent, and a month opens where the month before closed (zero when the account
-- had no row then). Returns each account and month that does not.
with rollforward as (

    select * from {{ ref('mart_receivables__ar_rollforward') }}

),

months as (

    select month, previous_month from {{ ref('int_movements__months') }}

)

select
    rollforward.month,
    rollforward.account_id,
    rollforward.opening_balance_usd,
    rollforward.closing_balance_usd,
    previous.closing_balance_usd as previous_closing_balance_usd
from rollforward
join months on months.month = rollforward.month
left join rollforward as previous
    on previous.account_id = rollforward.account_id and previous.month = months.previous_month
where rollforward.opening_balance_usd + rollforward.invoiced_usd - rollforward.collected_usd
      - rollforward.credited_usd <> rollforward.closing_balance_usd
   or (months.previous_month >= (select min(month) from months)
       and rollforward.opening_balance_usd <> coalesce(previous.closing_balance_usd, 0))
