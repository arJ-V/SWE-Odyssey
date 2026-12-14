-- The feature adoption page (ADR 0012): per week and tracked feature, the accounts and users that used it,
-- with the week's active accounts read from the metric active_accounts (ADR 0004) as the denominator of the
-- adoption rate. Every reporting week shows every feature.
with weeks as (

    select week_start, is_complete from {{ ref('int_product__weeks') }}

),

features as (

    select distinct feature, feature_area
    from {{ ref('int_product__features') }}
    where is_tracked_feature

),

usage as (

    select
        week_start,
        feature,
        count(*) as accounts_using,
        sum(users) as users,
        sum(events) as events,
        sum(sessions) as sessions
    from {{ ref('mart_product__feature_usage_weekly') }}
    group by week_start, feature

),

active as (

    select period_start as week_start, count(distinct account_id) as active_accounts
    from {{ ref('mtr_active_accounts') }}
    group by period_start

)

select
    weeks.week_start,
    features.feature,
    features.feature_area,
    weeks.is_complete,
    coalesce(usage.accounts_using, 0) as accounts_using,
    coalesce(usage.users, 0) as users,
    coalesce(usage.events, 0) as events,
    coalesce(usage.sessions, 0) as sessions,
    coalesce(active.active_accounts, 0) as active_accounts,
    round(coalesce(usage.accounts_using, 0) / nullif(active.active_accounts, 0), 4) as adoption_rate
from weeks
cross join features
left join usage on usage.week_start = weeks.week_start and usage.feature = features.feature
left join active on active.week_start = weeks.week_start
