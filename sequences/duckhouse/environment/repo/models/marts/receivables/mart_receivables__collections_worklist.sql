-- Finance operations' collections worklist (ADR 0011, "Collections"): every invoice past due at the end
-- of the business date, with its stage on the collections ladder, what that stage does, who acts, and
-- the account's owner in sales. The amount is in the invoice's own currency for the letters, and in USD.
with open_invoices as (

    select * from {{ ref('mart_receivables__open_invoices') }}
    where days_past_due > 0

),

stages as (

    select stage, stage_order, action, acted_by from {{ ref('int_ar__collection_stages') }}

)

select
    open_invoices.invoice_id,
    open_invoices.account_id,
    open_invoices.account_name,
    open_invoices.segment,
    open_invoices.owner_email,
    open_invoices.customer_ref,
    open_invoices.due_at_utc,
    open_invoices.days_past_due,
    open_invoices.collections_stage,
    stages.stage_order,
    stages.action,
    stages.acted_by,
    open_invoices.is_doubtful,
    open_invoices.currency,
    open_invoices.amount_due_minor,
    open_invoices.outstanding_usd,
    rank() over (order by stages.stage_order desc, open_invoices.outstanding_usd desc, open_invoices.invoice_id)
        as priority_rank
from open_invoices
join stages on stages.stage = open_invoices.collections_stage
