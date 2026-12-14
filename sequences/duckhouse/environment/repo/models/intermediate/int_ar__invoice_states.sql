-- Each invoice that is owed at the instant a month is measured at (int_movements__months: its last
-- instant, or the end of the business date for the month in progress), with how far past due it is then
-- and its aging bucket (ADR 0011). An invoice is owed from its issue until it is paid; a voided invoice
-- never was, in any month; an uncollectible one stays owed, and doubtful.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}

),

invoices as (

    select * from {{ ref('int_ar__invoices') }}
    where not is_void

),

buckets as (

    select bucket, bucket_order, min_days_past_due, max_days_past_due from {{ ref('int_ar__aging_buckets') }}

),

owed as (

    select
        months.month,
        months.measured_at_utc,
        invoices.invoice_id,
        invoices.account_id,
        invoices.currency,
        invoices.is_doubtful,
        invoices.issued_at_utc,
        invoices.due_at_utc,
        invoices.amount_due_minor,
        invoices.amount_due_usd,
        invoices.revenue_usd,
        cast(date_diff('day', invoices.due_at_utc, months.measured_at_utc) as integer) as days_past_due
    from months
    join invoices
        on invoices.issued_at_utc < months.measured_at_utc
        and (invoices.paid_at_utc is null or invoices.paid_at_utc >= months.measured_at_utc)

)

select
    owed.month,
    owed.invoice_id,
    owed.account_id,
    owed.currency,
    owed.is_doubtful,
    owed.issued_at_utc,
    owed.due_at_utc,
    owed.days_past_due,
    buckets.bucket,
    buckets.bucket_order,
    owed.amount_due_minor,
    owed.amount_due_usd as outstanding_usd,
    owed.revenue_usd as outstanding_revenue_usd
from owed
join buckets on owed.days_past_due between buckets.min_days_past_due and buckets.max_days_past_due
