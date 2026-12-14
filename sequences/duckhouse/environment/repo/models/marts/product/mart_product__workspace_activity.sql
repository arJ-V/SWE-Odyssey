-- Workspace activity (ADR 0012): per week, account and Siskin organization (a workspace), what the
-- workspace's users did and its share of the account's events that week. An account that works in several
-- workspaces shows one row for each; `organizations_in_account` says how many were active that week. The
-- account is the one each event counts for (mart_product__events), so a workspace's rows sit under the same
-- account as its activity in the metric active_accounts.
with events as (

    select * from {{ ref('mart_product__events') }}

),

sessions as (

    select week_start, account_id, org_id, count(*) as sessions
    from {{ ref('mart_product__sessions') }}
    group by week_start, account_id, org_id

),

workspaces as (

    select
        week_start,
        account_id,
        org_id,
        count(*) as events,
        count(*) filter (where is_qualifying) as qualifying_events,
        count(distinct user_id) as users,
        count(distinct event_day) as active_days
    from events
    group by week_start, account_id, org_id

)

select
    workspaces.week_start,
    workspaces.account_id,
    workspaces.org_id,
    workspaces.events,
    workspaces.qualifying_events,
    workspaces.users,
    workspaces.active_days,
    coalesce(sessions.sessions, 0) as sessions,
    round(workspaces.events / sum(workspaces.events) over (
        partition by workspaces.week_start, workspaces.account_id
    ), 4) as share_of_account_events,
    count(*) over (partition by workspaces.week_start, workspaces.account_id) as organizations_in_account
from workspaces
left join sessions
    on sessions.week_start = workspaces.week_start
    and sessions.account_id = workspaces.account_id
    and sessions.org_id = workspaces.org_id
