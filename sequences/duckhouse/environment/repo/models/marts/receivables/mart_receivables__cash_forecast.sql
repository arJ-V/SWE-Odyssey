-- Expected collections by week, from the end of the business date (ADR 0011): every invoice owed then and
-- not doubtful is expected on its due date, or, for an account that pays late, as many days after issue as
-- the account took on average over the last three months (mart_receivables__customer_balances); an invoice
-- already past that is expected in the first week. Weeks are ISO weeks (conventions C2).
with open_invoices as (

    select invoice_id, account_id, issued_at_utc, due_at_utc, outstanding_usd
    from {{ ref('mart_receivables__open_invoices') }}
    where not is_doubtful

),

habits as (

    select account_id, average_days_to_pay_3m from {{ ref('mart_receivables__customer_balances') }}

),

business as (

    select cast(business_date + interval 1 day as timestamp) as as_of_utc from {{ ref('int_calendar__business_date') }}

),

expected as (

    select
        open_invoices.invoice_id,
        open_invoices.account_id,
        open_invoices.outstanding_usd,
        greatest(
            open_invoices.due_at_utc,
            open_invoices.issued_at_utc + to_seconds(cast(coalesce(habits.average_days_to_pay_3m, 0) * 86400 as bigint)),
            business.as_of_utc
        ) as expected_at_utc
    from open_invoices
    cross join business
    left join habits on habits.account_id = open_invoices.account_id

)

select
    date_trunc('week', expected_at_utc)::date as week_start,
    cast(count(*) as bigint) as invoices,
    cast(count(distinct account_id) as bigint) as accounts,
    cast(sum(outstanding_usd) as decimal(18, 2)) as expected_usd
from expected
group by 1
