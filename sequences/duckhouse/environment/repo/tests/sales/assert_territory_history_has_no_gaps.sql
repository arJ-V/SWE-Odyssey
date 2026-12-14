-- ADR 0006 and the territory history's own rule: an account's periods cover every instant from its creation on.
-- Each period ends where the next one starts, the last one is open, and the first starts when the account
-- history's first period does. Returns each account and period that breaks this.
with periods as (

    select
        account_id,
        valid_from,
        valid_to,
        lead(valid_from) over (partition by account_id order by valid_from) as next_valid_from,
        row_number() over (partition by account_id order by valid_from) as nth
    from {{ ref('mart_sales__territory_history') }}

),

history as (

    select account_id, min(valid_from) as first_valid_from
    from {{ ref('dim_accounts__history') }}
    group by account_id

)

select periods.*, history.first_valid_from
from periods
full join history on history.account_id = periods.account_id and periods.nth = 1
where (periods.next_valid_from is not null and periods.next_valid_from <> periods.valid_to)
   or (periods.next_valid_from is null and periods.valid_to <> timestamp '9999-12-31 00:00:00')
   or (periods.nth = 1 and periods.valid_from <> history.first_valid_from)
   or (history.account_id is not null and periods.account_id is null)
