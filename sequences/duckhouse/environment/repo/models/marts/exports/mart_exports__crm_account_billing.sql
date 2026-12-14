-- What the CRM shows sales about each account's billing (exports/crm_account_billing.yml, ADR 0013): one row
-- per account the CRM still holds (mart_exports__living_accounts), with its receivables at the end of the
-- business date (mart_receivables__customer_balances) and its subscription MRR at the close of the latest
-- month (revenue movements). An account with no billing is sent with zeros, so a balance that went to
-- zero clears in the CRM too.
with living as (

    select account_id, is_internal from {{ ref('mart_exports__living_accounts') }}

),

balances as (

    select * from {{ ref('mart_receivables__customer_balances') }}

),

latest as (

    select month from {{ ref('int_movements__months') }}
    qualify month = max(month) over ()

),

recurring as (

    select account_months.account_id, account_months.closing_mrr_usd
    from {{ ref('mart_movements__account_months') }} as account_months
    join latest on latest.month = account_months.month

),

business as (

    select business_date from {{ ref('int_calendar__business_date') }}

)

select
    living.account_id,
    business.business_date as as_of_date,
    cast(coalesce(balances.balance_usd, 0) as decimal(18, 2)) as balance_usd,
    cast(coalesce(balances.past_due_usd, 0) as decimal(18, 2)) as past_due_usd,
    cast(coalesce(balances.open_invoices, 0) as bigint) as open_invoices,
    cast(coalesce(balances.oldest_days_past_due, 0) as integer) as oldest_days_past_due,
    balances.last_paid_at_utc,
    coalesce(balances.is_on_credit_hold, false) as is_on_credit_hold,
    coalesce(balances.hold_reason, '') as hold_reason,
    cast(coalesce(recurring.closing_mrr_usd, 0) as decimal(18, 2)) as closing_mrr_usd
from living
cross join business
left join balances on balances.account_id = living.account_id
left join recurring on recurring.account_id = living.account_id
where not living.is_internal
