-- Churn risk at the business date, for every account customer success looks after (mart_cs__accounts):
-- which warning signs it shows, the points they add up to and the risk level, with the MRR that churn would
-- take. The signs and their points:
--
--   usage_falling          product events falling, or the account dormant (3)
--   usage_gone_quiet       a paying account with no product event in 21 days (2)
--   mrr_falling          less MRR than three months before (3)
--   payment_trouble        on credit hold, or an invoice more than 30 days past due (2)
--   health_worsened        its health band worsened in the latest month (mart_cs__health_band_changes) (2)
--   support_strain         3 or more service targets missed in 13 weeks, or a ticket past escalation (1)
--   owner_changed          the account changed owner in the last 90 days (mart_sales__owner_changes) (1)
--
-- high at 6 points or more, medium at 3, low below. Only paying accounts carry MRR at risk.
with accounts as (

    select account_id, account_name, segment, owner_email from {{ ref('mart_cs__accounts') }}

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

latest as (

    select max(month) as month from {{ ref('int_movements__months') }}

),

worsened as (

    select changes.account_id
    from {{ ref('mart_cs__health_band_changes') }} as changes
    join latest on latest.month = changes.month
    where changes.direction = 'worsened'

),

business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

owner_changes as (

    select distinct changes.account_id
    from {{ ref('mart_sales__owner_changes') }} as changes
    cross join business
    where changes.change_type in ('assigned', 'transferred')
      and not changes.is_at_creation
      and changes.changed_at_utc >= business.business_end_utc - interval 90 day

),

signs as (

    select
        accounts.account_id,
        accounts.account_name,
        accounts.segment,
        accounts.owner_email,
        billing.current_mrr_usd,
        product.event_trend = 'falling' or product.engagement_tier = 'dormant' as usage_falling,
        billing.current_mrr_usd > 0 and coalesce(product.days_since_last_event, 9999) > 21 as usage_gone_quiet,
        billing.mrr_change_3m_usd < 0 as mrr_falling,
        billing.is_on_credit_hold or billing.oldest_days_past_due > 30 as payment_trouble,
        worsened.account_id is not null as health_worsened,
        support.missed_targets_13w >= 3 or support.has_escalated_ticket as support_strain,
        owner_changes.account_id is not null as owner_changed
    from accounts
    join billing on billing.account_id = accounts.account_id
    join product on product.account_id = accounts.account_id
    join support on support.account_id = accounts.account_id
    left join worsened on worsened.account_id = accounts.account_id
    left join owner_changes on owner_changes.account_id = accounts.account_id

),

pointed as (

    select
        *,
        3 * usage_falling::integer
        + 2 * usage_gone_quiet::integer
        + 3 * mrr_falling::integer
        + 2 * payment_trouble::integer
        + 2 * health_worsened::integer
        + 1 * support_strain::integer
        + 1 * owner_changed::integer as risk_points
    from signs

)

select
    account_id,
    account_name,
    segment,
    owner_email,
    usage_falling,
    usage_gone_quiet,
    mrr_falling,
    payment_trouble,
    health_worsened,
    support_strain,
    owner_changed,
    cast(risk_points as integer) as risk_points,
    case when risk_points >= 6 then 'high' when risk_points >= 3 then 'medium' else 'low' end as risk_level,
    concat_ws(', ',
        case when usage_falling then 'usage falling' end,
        case when usage_gone_quiet then 'usage gone quiet' end,
        case when mrr_falling then 'MRR falling' end,
        case when payment_trouble then 'payment trouble' end,
        case when health_worsened then 'health worsened' end,
        case when support_strain then 'support strain' end,
        case when owner_changed then 'owner changed' end
    ) as risk_reasons,
    cast(case when current_mrr_usd > 0 then current_mrr_usd else 0 end as decimal(18, 2)) as mrr_at_risk_usd
from pointed
