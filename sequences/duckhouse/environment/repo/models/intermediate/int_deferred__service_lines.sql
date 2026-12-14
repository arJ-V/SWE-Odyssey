-- Revenue lines with the service period they pay for (ADR 0011, deferred revenue): each line of
-- int_revenue__lines (tax left out, USD at the issue month's rate) is earned evenly over its invoice's
-- billed period, from period_start to period_end. A line whose period is empty is earned at its start.
-- The plan is the line's own (subscription lines name one); other lines have none.
with lines as (

    select line_id, invoice_id, account_id, month, amount_usd from {{ ref('int_revenue__lines') }}

),

line_plans as (

    select line_id, plan_code from {{ ref('stg_tallybird__invoice_lines') }}

),

invoices as (

    select invoice_id, issued_at_utc, period_start_utc, period_end_utc from {{ ref('stg_tallybird__invoices') }}

)

select
    lines.line_id,
    lines.invoice_id,
    lines.account_id,
    coalesce(line_plans.plan_code, 'none') as plan_code,
    lines.month as billed_month,
    invoices.issued_at_utc,
    invoices.period_start_utc as service_start_utc,
    greatest(invoices.period_end_utc, invoices.period_start_utc) as service_end_utc,
    cast(epoch(greatest(invoices.period_end_utc, invoices.period_start_utc) - invoices.period_start_utc) as bigint)
        as service_seconds,
    lines.amount_usd
from lines
join invoices on invoices.invoice_id = lines.invoice_id
left join line_plans on line_plans.line_id = lines.line_id
