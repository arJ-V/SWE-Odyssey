-- The receivables roll-forward per account and month (ADR 0011): what the account owed at the month's
-- start, what was invoiced, collected and credited in it, and what it owed at the instant the month is
-- measured at. closing = opening + invoiced - collected - credited, to the cent, and each month opens
-- where the one before closed. Invoices count at their amount due (tax included) at the rate of the
-- month they were issued; a voided invoice counts nowhere. Credits count in the month they were issued
-- (int_ar__credits). Tallybird's feeds carry no refunds and no partial payments, so credit beyond what an
-- account owes stays on its ledger as a negative balance.
with months as (

    select month, cast(month as timestamp) as starts_at_utc, measured_at_utc from {{ ref('int_movements__months') }}

),

invoices as (

    select account_id, issued_at_utc, paid_at_utc, amount_due_usd from {{ ref('int_ar__invoices') }}
    where not is_void

),

credits as (

    select month, account_id, credited_usd from {{ ref('int_ar__credits') }}

),

invoice_flows as (

    select
        months.month,
        invoices.account_id,
        sum(case
            when invoices.issued_at_utc < months.starts_at_utc
             and (invoices.paid_at_utc is null or invoices.paid_at_utc >= months.starts_at_utc)
            then invoices.amount_due_usd else 0 end) as opening_invoices_usd,
        sum(case when invoices.issued_at_utc >= months.starts_at_utc then invoices.amount_due_usd else 0 end) as invoiced_usd,
        sum(case
            when invoices.paid_at_utc >= months.starts_at_utc and invoices.paid_at_utc < months.measured_at_utc
            then invoices.amount_due_usd else 0 end) as collected_usd
    from months
    join invoices on invoices.issued_at_utc < months.measured_at_utc
    group by months.month, invoices.account_id

),

credit_flows as (

    select
        months.month,
        credits.account_id,
        sum(case when credits.month < months.month then credits.credited_usd else 0 end) as credited_before_usd,
        sum(case when credits.month = months.month then credits.credited_usd else 0 end) as credited_usd
    from months
    join credits on credits.month <= months.month
    group by months.month, credits.account_id

),

flows as (

    select
        coalesce(invoice_flows.month, credit_flows.month) as month,
        coalesce(invoice_flows.account_id, credit_flows.account_id) as account_id,
        coalesce(invoice_flows.opening_invoices_usd, 0) - coalesce(credit_flows.credited_before_usd, 0) as opening_balance_usd,
        coalesce(invoice_flows.invoiced_usd, 0) as invoiced_usd,
        coalesce(invoice_flows.collected_usd, 0) as collected_usd,
        coalesce(credit_flows.credited_usd, 0) as credited_usd
    from invoice_flows
    full outer join credit_flows
        on credit_flows.month = invoice_flows.month and credit_flows.account_id = invoice_flows.account_id

)

select
    month,
    account_id,
    cast(opening_balance_usd as decimal(18, 2)) as opening_balance_usd,
    cast(invoiced_usd as decimal(18, 2)) as invoiced_usd,
    cast(collected_usd as decimal(18, 2)) as collected_usd,
    cast(credited_usd as decimal(18, 2)) as credited_usd,
    cast(opening_balance_usd + invoiced_usd - collected_usd - credited_usd as decimal(18, 2)) as closing_balance_usd
from flows
where opening_balance_usd <> 0 or invoiced_usd <> 0 or collected_usd <> 0 or credited_usd <> 0
