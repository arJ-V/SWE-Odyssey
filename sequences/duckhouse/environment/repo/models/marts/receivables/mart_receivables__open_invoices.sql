-- Every invoice owed at the end of the business date (conventions C4), with its account, how far past
-- due it is, its aging bucket and, once past due, its collections stage (ADR 0011). The receivables
-- dashboard's invoice list; the collections worklist is the past-due part of it.
with months as (

    select month from {{ ref('int_movements__months') }}
    qualify month = max(month) over ()

),

states as (

    select states.*
    from {{ ref('int_ar__invoice_states') }} as states
    join months on months.month = states.month

),

stages as (

    select stage, stage_order, min_days_past_due, max_days_past_due from {{ ref('int_ar__collection_stages') }}

),

invoices as (

    select invoice_id, customer_ref, terms_days, paid_at_utc, status from {{ ref('int_ar__invoices') }}

),

accounts as (

    select account_id, account_name, segment, owner_email from {{ ref('dim_accounts') }}

)

select
    states.invoice_id,
    invoices.customer_ref,
    states.account_id,
    accounts.account_name,
    accounts.segment,
    accounts.owner_email,
    invoices.status,
    states.currency,
    states.issued_at_utc,
    invoices.terms_days,
    states.due_at_utc,
    states.days_past_due,
    states.bucket,
    stages.stage as collections_stage,
    states.is_doubtful,
    states.amount_due_minor,
    states.outstanding_usd,
    states.outstanding_revenue_usd
from states
join invoices on invoices.invoice_id = states.invoice_id
left join stages on states.days_past_due between stages.min_days_past_due and stages.max_days_past_due
left join accounts on accounts.account_id = states.account_id
