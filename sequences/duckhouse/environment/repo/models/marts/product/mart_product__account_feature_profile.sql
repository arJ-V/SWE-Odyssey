-- Each account's feature profile at the business date (ADR 0012): which tracked features it used in the last
-- 28 reporting days, how broad its use is, and the feature it used most. Breadth counts features of the
-- build and collaborate areas (queries, reports, alerts, sharing, invitations), which product treats as the
-- core of the product; dashboards and exports alone are reading, not building.
with events as (

    select account_id, feature, feature_area, event_day
    from {{ ref('mart_product__events') }}
    where is_tracked_feature

),

recent_days as (

    select day from {{ ref('int_product__days') }}
    where days_before_business_date < 28

),

recent as (

    select events.*
    from events
    join recent_days on recent_days.day = events.event_day

),

ranked as (

    select
        account_id,
        feature,
        count(*) as events,
        row_number() over (partition by account_id order by count(*) desc, feature) as feature_rank
    from recent
    group by account_id, feature

),

accounts as (

    select account_id, count(distinct feature) as features_used_ever
    from events
    group by account_id

)

select
    accounts.account_id,
    accounts.features_used_ever,
    count(distinct recent.feature) as features_used_28d,
    count(distinct recent.feature) filter (where recent.feature_area in ('build', 'collaborate')) as core_breadth_28d,
    coalesce(bool_or(recent.feature = 'dashboards'), false) as uses_dashboards,
    coalesce(bool_or(recent.feature = 'queries'), false) as uses_queries,
    coalesce(bool_or(recent.feature = 'reports'), false) as uses_reports,
    coalesce(bool_or(recent.feature = 'sharing'), false) as uses_sharing,
    coalesce(bool_or(recent.feature = 'exports'), false) as uses_exports,
    coalesce(bool_or(recent.feature = 'invitations'), false) as uses_invitations,
    coalesce(bool_or(recent.feature = 'alerts'), false) as uses_alerts,
    coalesce(bool_or(recent.feature = 'settings'), false) as uses_settings,
    min(ranked.feature) as primary_feature
from accounts
left join recent on recent.account_id = accounts.account_id
left join ranked on ranked.account_id = accounts.account_id and ranked.feature_rank = 1
group by accounts.account_id, accounts.features_used_ever
