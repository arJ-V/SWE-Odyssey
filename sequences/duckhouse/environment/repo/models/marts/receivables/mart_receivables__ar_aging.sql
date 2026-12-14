-- Accounts receivable aging per account and month (ADR 0011): what each account owed at the instant the
-- month is measured at, by how far past due, with the revenue part of it and what is doubtful. Every
-- invoice owed then counts once, at its latest revision, in USD at the rate of the month it was issued.
with states as (

    select * from {{ ref('int_ar__invoice_states') }}

)

select
    month,
    account_id,
    cast(count(*) as bigint) as open_invoices,
    cast(coalesce(sum(outstanding_usd) filter (where bucket = 'current'), 0) as decimal(18, 2)) as current_usd,
    cast(coalesce(sum(outstanding_usd) filter (where bucket = 'past_due_1_30'), 0) as decimal(18, 2)) as past_due_1_30_usd,
    cast(coalesce(sum(outstanding_usd) filter (where bucket = 'past_due_31_60'), 0) as decimal(18, 2)) as past_due_31_60_usd,
    cast(coalesce(sum(outstanding_usd) filter (where bucket = 'past_due_61_90'), 0) as decimal(18, 2)) as past_due_61_90_usd,
    cast(coalesce(sum(outstanding_usd) filter (where bucket = 'past_due_over_90'), 0) as decimal(18, 2)) as past_due_over_90_usd,
    cast(coalesce(sum(outstanding_usd) filter (where days_past_due > 0), 0) as decimal(18, 2)) as past_due_usd,
    cast(sum(outstanding_usd) as decimal(18, 2)) as outstanding_usd,
    cast(sum(outstanding_revenue_usd) as decimal(18, 2)) as outstanding_revenue_usd,
    cast(coalesce(sum(outstanding_usd) filter (where is_doubtful), 0) as decimal(18, 2)) as doubtful_usd,
    cast(max(days_past_due) as integer) as oldest_days_past_due
from states
group by month, account_id
