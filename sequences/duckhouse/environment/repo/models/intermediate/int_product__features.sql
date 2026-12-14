-- Siskin's events as product features (ADR 0012). The event catalog (seeds/siskin_event_catalog.csv) says
-- which events count as activity; this model says which feature each event belongs to, the feature's area,
-- and where the event sits in the two product funnels (the onboarding funnel of a new user, the report loop
-- of a session). An event the catalog adds lands in feature `other` until it is given one here
-- (tests/product/assert_every_event_has_a_feature.sql).
with catalog as (

    select event_name, qualifies from {{ ref('siskin_event_catalog') }}

),

features as (

    select
        event_name,
        qualifies,
        case event_name
            when 'session_started' then 'navigation'
            when 'page_viewed' then 'navigation'
            when 'dashboard_viewed' then 'dashboards'
            when 'query_run' then 'queries'
            when 'report_created' then 'reports'
            when 'report_shared' then 'sharing'
            when 'export_run' then 'exports'
            when 'invite_sent' then 'invitations'
            when 'alert_configured' then 'alerts'
            when 'settings_changed' then 'settings'
            when 'heartbeat' then 'monitoring'
            else 'other'
        end as feature
    from catalog

)

select
    event_name,
    feature,
    case
        when feature = 'navigation' then 'navigation'
        when feature in ('dashboards', 'exports') then 'consume'
        when feature in ('queries', 'reports', 'alerts') then 'build'
        when feature in ('sharing', 'invitations') then 'collaborate'
        when feature = 'settings' then 'administer'
        when feature = 'monitoring' then 'system'
        else 'other'
    end as feature_area,
    qualifies as is_qualifying,
    feature not in ('navigation', 'monitoring', 'other') as is_tracked_feature,
    -- The onboarding funnel: a new user's first event is step 1.
    case event_name
        when 'dashboard_viewed' then 2
        when 'query_run' then 3
        when 'report_created' then 4
        when 'report_shared' then 5
        when 'invite_sent' then 6
    end as onboarding_step,
    -- The report loop of a session: the session itself is step 1.
    case event_name
        when 'query_run' then 2
        when 'report_created' then 3
        when 'report_shared' then 4
    end as session_step
from features
