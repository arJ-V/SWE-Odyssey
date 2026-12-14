-- Each account's receivables at the end of the business date (ADR 0011): its ledger balance (the
-- roll-forward's closing, credits applied), what it owes on invoices and how much of that is past due, its
-- oldest past-due invoice, when it last paid, how fast it paid over the last three months and whether it is
-- on credit hold. One row per account with any invoice or credit; UNMAPPED is billing no account owns.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}
    qualify month = max(month) over ()

),

ledger as (

    select account_id, sum(credited_usd) as credited_to_date_usd
    from {{ ref('mart_receivables__ar_rollforward') }}
    group by account_id

),

closing as (

    select rollforward.account_id, rollforward.closing_balance_usd
    from {{ ref('mart_receivables__ar_rollforward') }} as rollforward
    join months on months.month = rollforward.month

),

aging as (

    select aging.account_id, aging.outstanding_usd, aging.past_due_usd, aging.oldest_days_past_due, aging.open_invoices
    from {{ ref('mart_receivables__ar_aging') }} as aging
    join months on months.month = aging.month

),

invoices as (

    select account_id, issued_at_utc, paid_at_utc, due_at_utc from {{ ref('int_ar__invoices') }}
    where not is_void

),

payments as (

    select
        invoices.account_id,
        max(invoices.paid_at_utc) as last_paid_at_utc,
        avg(epoch(invoices.paid_at_utc - invoices.issued_at_utc) / 86400.0)
            filter (where invoices.paid_at_utc >= months.measured_at_utc - interval 3 month) as days_to_pay_3m
    from invoices
    cross join months
    where invoices.paid_at_utc is not null
    group by invoices.account_id

),

holds as (

    select account_id, hold_reason from {{ ref('mart_receivables__credit_holds') }}

),

accounts as (

    select distinct account_id from invoices
    union
    select account_id from ledger

)

select
    accounts.account_id,
    cast(coalesce(closing.closing_balance_usd, 0) as decimal(18, 2)) as balance_usd,
    cast(coalesce(aging.outstanding_usd, 0) as decimal(18, 2)) as invoices_outstanding_usd,
    cast(coalesce(aging.past_due_usd, 0) as decimal(18, 2)) as past_due_usd,
    cast(coalesce(aging.open_invoices, 0) as bigint) as open_invoices,
    cast(aging.oldest_days_past_due as integer) as oldest_days_past_due,
    cast(coalesce(ledger.credited_to_date_usd, 0) as decimal(18, 2)) as credited_to_date_usd,
    payments.last_paid_at_utc,
    cast(round(payments.days_to_pay_3m, 1) as double) as average_days_to_pay_3m,
    holds.account_id is not null as is_on_credit_hold,
    holds.hold_reason
from accounts
left join closing on closing.account_id = accounts.account_id
left join aging on aging.account_id = accounts.account_id
left join ledger on ledger.account_id = accounts.account_id
left join payments on payments.account_id = accounts.account_id
left join holds on holds.account_id = accounts.account_id
