-- Product analytics' events (ADR 0012): one row per event of the product fact, keyed as the fact keys an
-- event, from the users the metric active_accounts counts (its registry's filters: our own accounts, our
-- staff and Siskin's monitors are left out), with the event's feature and its day, week and month.
--
-- Every product mart reads events from here and nowhere else. The fact is the only place product history
-- older than Siskin's landing window exists (ADR 0007), so nothing in product analytics reads
-- stg_siskin__events. An event counts for the account the fact gives it (`account_id`), as the metric's.
with events as (

    select * from {{ ref('fct_product_events') }}
    where {{ dh_metric_filters('active_accounts') }}

),

features as (

    select * from {{ ref('int_product__features') }}

)

select
    events.event_id,
    events.event_at_utc,
    events.org_id,
    events.account_id,
    events.user_id,
    events.event_name,
    coalesce(features.feature, 'other') as feature,
    coalesce(features.feature_area, 'other') as feature_area,
    events.is_qualifying,
    coalesce(features.is_tracked_feature, false) as is_tracked_feature,
    features.onboarding_step,
    features.session_step,
    events.event_at_utc::date as event_day,
    date_trunc('week', events.event_at_utc)::date as week_start,
    date_trunc('month', events.event_at_utc)::date as month
from events
left join features on features.event_name = events.event_name
