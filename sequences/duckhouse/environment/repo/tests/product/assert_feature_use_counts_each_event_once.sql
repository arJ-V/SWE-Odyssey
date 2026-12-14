-- ADR 0012: feature use counts each event of a tracked feature once. Its events, summed over weeks and
-- accounts, equal the tracked events of mart_product__events, and its sessions never exceed its events.
-- Returns the totals when they differ.
with events as (

    select count(*) as events
    from {{ ref('mart_product__events') }}
    where is_tracked_feature

),

usage as (

    select coalesce(sum(events), 0) as events, coalesce(sum(sessions), 0) as sessions
    from {{ ref('mart_product__feature_usage_weekly') }}

)

select events.events as tracked_events, usage.events as counted_events, usage.sessions as counted_sessions
from events
cross join usage
where events.events <> usage.events or usage.sessions > usage.events
