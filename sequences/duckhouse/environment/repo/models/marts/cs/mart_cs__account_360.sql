-- The account view: one row per account customer success looks after (mart_cs__accounts), everything an
-- owner opens a call with. Who it is (CRM, territory, owner and since when), what it pays (MRR, ARR, lifecycle;
-- ADR 0010), what it owes (ADR 0011), how it uses the product (ADR 0012), how support is going, its health
-- and churn risk, and the last time anything happened: its last product event, payment and ticket.
with accounts as (

    select * from {{ ref('mart_cs__accounts') }}

),

ownership as (

    select account_id, valid_from as owned_since_utc
    from {{ ref('mart_sales__ownership_periods') }}
    where ended_by = 'open'

),

health as (

    select account_id, health_score, health_band, primary_driver from {{ ref('mart_cs__health_scores') }}

),

risk as (

    select account_id, risk_level, risk_reasons from {{ ref('mart_cs__churn_risk') }}

),

billing as (

    select * from {{ ref('mart_cs__billing_signals') }}

),

product as (

    select * from {{ ref('mart_cs__product_signals') }}

),

support as (

    select * from {{ ref('mart_cs__support_signals') }}

),

last_ticket as (

    select account_id, max(opened_at_utc) as last_ticket_at_utc
    from {{ ref('mart_support__tickets') }}
    group by account_id

)

select
    accounts.account_id,
    accounts.account_name,
    accounts.status,
    accounts.segment,
    accounts.region,
    accounts.territory,
    accounts.owner_email,
    ownership.owned_since_utc,
    accounts.customer_since_utc,
    accounts.tenure_days,
    billing.current_mrr_usd,
    cast(12 * billing.current_mrr_usd as decimal(18, 2)) as current_arr_usd,
    billing.mrr_change_3m_usd,
    billing.lifecycle_state,
    billing.first_mrr_month,
    billing.months_paid,
    billing.past_due_usd,
    billing.oldest_days_past_due,
    billing.is_on_credit_hold,
    billing.late_payment_share_6m,
    billing.last_paid_at_utc,
    product.engagement_tier,
    product.event_trend,
    product.users_28d,
    product.active_weeks_12,
    product.primary_feature,
    product.last_event_day,
    support.open_tickets,
    support.opened_tickets_13w,
    support.missed_targets_13w,
    last_ticket.last_ticket_at_utc,
    health.health_score,
    health.health_band,
    health.primary_driver,
    risk.risk_level,
    risk.risk_reasons
from accounts
left join ownership on ownership.account_id = accounts.account_id
left join health on health.account_id = accounts.account_id
left join risk on risk.account_id = accounts.account_id
left join billing on billing.account_id = accounts.account_id
left join product on product.account_id = accounts.account_id
left join support on support.account_id = accounts.account_id
left join last_ticket on last_ticket.account_id = accounts.account_id
