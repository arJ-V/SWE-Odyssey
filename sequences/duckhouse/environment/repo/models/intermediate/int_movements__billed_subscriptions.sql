-- Subscription lines billed per Tallybird customer, plan and month: the revenue lines (int_revenue__lines,
-- by the UTC month of their invoice, in USD at that month's rate) whose kind is subscription. Prorations
-- are one-off and never recurring; tax is not revenue. The account is the crosswalk's (conventions C1).
with lines as (

    select line_id, customer_ref, account_id, month, currency, amount_usd from {{ ref('int_revenue__lines') }}

),

kinds as (

    select line_id, kind, plan_code from {{ ref('stg_tallybird__invoice_lines') }}

)

select
    lines.month,
    lines.customer_ref,
    lines.account_id,
    coalesce(kinds.plan_code, 'unknown') as plan_code,
    min(lines.currency) as currency,
    cast(count(*) as bigint) as subscription_lines,
    cast(sum(lines.amount_usd) as decimal(18, 2)) as billed_usd
from lines
join kinds on kinds.line_id = lines.line_id
where kinds.kind = 'subscription'
group by lines.month, lines.customer_ref, lines.account_id, coalesce(kinds.plan_code, 'unknown')
