-- How each account pays, per month of payment (ADR 0011): invoices paid, how many by their due date,
-- what was collected, and the average days from issue to payment and, for late ones, past the due date.
-- A voided invoice was never owed and never paid.
with months as (

    select month from {{ ref('int_movements__months') }}

),

paid as (

    select
        date_trunc('month', paid_at_utc)::date as month,
        account_id,
        amount_due_usd,
        epoch(paid_at_utc - issued_at_utc) / 86400.0 as days_to_pay,
        epoch(paid_at_utc - due_at_utc) / 86400.0 as days_after_due
    from {{ ref('int_ar__invoices') }}
    where paid_at_utc is not null and not is_void

)

select
    paid.month,
    paid.account_id,
    cast(count(*) as bigint) as invoices_paid,
    cast(count(*) filter (where paid.days_after_due <= 0) as bigint) as paid_on_time,
    cast(count(*) filter (where paid.days_after_due > 0) as bigint) as paid_late,
    cast(sum(paid.amount_due_usd) as decimal(18, 2)) as collected_usd,
    cast(round(avg(paid.days_to_pay), 1) as double) as average_days_to_pay,
    cast(round(avg(paid.days_after_due) filter (where paid.days_after_due > 0), 1) as double) as average_days_late
from paid
join months on months.month = paid.month
group by paid.month, paid.account_id
