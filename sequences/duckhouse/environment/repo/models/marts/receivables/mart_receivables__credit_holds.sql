-- Accounts on credit hold at the end of the business date (ADR 0011, "Collections"): an account with an
-- invoice at the last stage of the collections ladder, or one Tallybird marked uncollectible. Sales sees
-- the hold in the CRM (exports/crm_account_billing.yml); no new order is booked while it lasts.
with worklist as (

    select * from {{ ref('mart_receivables__collections_worklist') }}

),

open_invoices as (

    select * from {{ ref('mart_receivables__open_invoices') }}

),

held as (

    select
        account_id,
        bool_or(collections_stage = 'escalated') as has_escalated,
        bool_or(is_doubtful) as has_doubtful,
        count(*) as invoices_on_hold,
        min(due_at_utc) as oldest_due_at_utc,
        max(days_past_due) as oldest_days_past_due
    from open_invoices
    where collections_stage = 'escalated' or is_doubtful
    group by account_id

),

past_due as (

    select account_id, sum(outstanding_usd) as past_due_usd from worklist group by account_id

)

select
    held.account_id,
    case
        when held.has_escalated and held.has_doubtful then 'escalated_and_uncollectible'
        when held.has_escalated then 'escalated'
        else 'uncollectible'
    end as hold_reason,
    cast(held.invoices_on_hold as bigint) as invoices_on_hold,
    held.oldest_due_at_utc,
    cast(held.oldest_days_past_due as integer) as oldest_days_past_due,
    cast(coalesce(past_due.past_due_usd, 0) as decimal(18, 2)) as past_due_usd
from held
left join past_due on past_due.account_id = held.account_id
