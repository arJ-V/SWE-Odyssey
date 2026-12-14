-- One row per Tallybird invoice, as its latest revision has it (stg_tallybird__invoices), with what
-- receivables need (ADR 0011): the account it is owed by (the crosswalk, conventions C1), its payment terms
-- and due date, what is owed in USD at the rate of the month it was issued (never revalued), and the
-- revenue part of it.
with invoices as (

    select
        invoice_id,
        customer_ref,
        currency,
        status,
        issued_at_utc,
        paid_at_utc,
        period_start_utc,
        period_end_utc,
        amount_due_minor
    from {{ ref('stg_tallybird__invoices') }}

),

crosswalk as (

    select customer_ref, account_id from {{ ref('int_accounts__crosswalk') }}

),

accounts as (

    select account_id, segment from {{ ref('int_accounts__current') }}

),

terms as (

    select segment, terms_days, is_default from {{ ref('int_ar__payment_terms') }}

),

fx as (

    select month, currency, usd_per_unit from {{ ref('fx_monthly') }}

),

revenue as (

    select invoice_id, revenue_lines, revenue_usd from {{ ref('int_ar__invoice_revenue') }}

),

joined as (

    select
        invoices.*,
        coalesce(crosswalk.account_id, 'UNMAPPED') as account_id,
        coalesce(terms.terms_days, (select terms_days from terms where is_default)) as terms_days,
        fx.usd_per_unit,
        revenue.revenue_lines,
        revenue.revenue_usd
    from invoices
    left join crosswalk on crosswalk.customer_ref = invoices.customer_ref
    left join accounts on accounts.account_id = crosswalk.account_id
    left join terms on terms.segment = accounts.segment and not terms.is_default
    left join fx on fx.month = date_trunc('month', invoices.issued_at_utc)::date and fx.currency = invoices.currency
    left join revenue on revenue.invoice_id = invoices.invoice_id

)

select
    invoice_id,
    customer_ref,
    account_id,
    currency,
    status,
    status = 'void' as is_void,
    status = 'uncollectible' as is_doubtful,
    issued_at_utc,
    date_trunc('month', issued_at_utc)::date as issued_month,
    terms_days,
    issued_at_utc + to_days(terms_days) as due_at_utc,
    paid_at_utc,
    period_start_utc,
    period_end_utc,
    amount_due_minor,
    {{ dh_minor_to_usd('amount_due_minor', 'usd_per_unit') }} as amount_due_usd,
    cast(coalesce(revenue_lines, 0) as bigint) as revenue_lines,
    cast(coalesce(revenue_usd, 0) as decimal(18, 2)) as revenue_usd
from joined
