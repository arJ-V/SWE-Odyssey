-- Accounts that stopped using the product (ADR 0012), for customer success's weekly call list: every account
-- whose engagement tier is dormant at the business date (no event in the last 28 reporting days), with when
-- it was last seen, how many users it had at its busiest week, and who owns it. Accounts the CRM no longer
-- holds have no owner and are listed last.
with engagement as (

    select * from {{ ref('mart_product__account_engagement') }}
    where engagement_tier = 'dormant'

),

history as (

    select
        account_id,
        max(users) as peak_weekly_users,
        sum(events) as lifetime_events,
        count(*) filter (where is_active) as lifetime_active_weeks,
        max(week_start) filter (where is_active) as last_active_week
    from {{ ref('mart_product__account_activity_weekly') }}
    group by account_id

)

select
    engagement.account_id,
    engagement.account_name,
    engagement.segment,
    engagement.owner_email,
    engagement.first_event_day,
    engagement.last_event_day,
    engagement.days_since_last_event,
    engagement.events_previous_28d,
    coalesce(history.peak_weekly_users, 0) as peak_weekly_users,
    coalesce(history.lifetime_events, 0) as lifetime_events,
    coalesce(history.lifetime_active_weeks, 0) as lifetime_active_weeks,
    history.last_active_week,
    row_number() over (
        order by engagement.owner_email is null, history.peak_weekly_users desc nulls last, engagement.account_id
    ) as call_order
from engagement
left join history on history.account_id = engagement.account_id
