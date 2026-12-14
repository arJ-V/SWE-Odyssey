-- Logos: which CRM accounts were paying customers in each month (ADR 0010). A logo is an account that, at
-- the month's last instant, was active in the CRM and whose billing reference then (the account history,
-- ADR 0006) was billed for a subscription in the month. Unlike MRR, which is reported under today's
-- accounts, logos are counted as the CRM had them in each month. Our own accounts are never logos.
with status as (

    select month, account_id, status, segment, owner_email, billing_ref
    from {{ ref('mart_movements__account_status_months') }}

),

billed as (

    select month, customer_ref, sum(billed_usd) as billed_usd
    from {{ ref('int_movements__billed_subscriptions') }}
    group by month, customer_ref

),

internal as (

    select account_id from {{ ref('dim_accounts') }} where is_internal

)

select
    status.month,
    status.account_id,
    status.status,
    status.segment,
    status.owner_email,
    status.billing_ref,
    coalesce(billed.billed_usd, 0) > 0 as is_billed,
    status.status = 'active' and coalesce(billed.billed_usd, 0) > 0 as is_customer
from status
left join billed on billed.customer_ref = status.billing_ref and billed.month = status.month
where status.account_id not in (select account_id from internal)
