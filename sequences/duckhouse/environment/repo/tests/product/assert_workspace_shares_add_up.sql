-- ADR 0012: an account's workspaces hold all of its events in a week. Their shares add up to one, their events
-- to the account's events in mart_product__account_activity_weekly, and the number of workspaces matches.
-- Returns each account and week that does not.
with workspaces as (

    select
        week_start,
        account_id,
        sum(share_of_account_events) as shares,
        sum(events) as events,
        count(*) as workspaces,
        max(organizations_in_account) as organizations_in_account
    from {{ ref('mart_product__workspace_activity') }}
    group by week_start, account_id

),

accounts as (

    select week_start, account_id, events, organizations
    from {{ ref('mart_product__account_activity_weekly') }}

)

select workspaces.*, accounts.events as account_events
from workspaces
full join accounts
    on accounts.week_start = workspaces.week_start
    and accounts.account_id = workspaces.account_id
where abs(coalesce(workspaces.shares, 0) - 1) > 0.001
   or coalesce(workspaces.events, -1) <> coalesce(accounts.events, -1)
   or workspaces.workspaces <> workspaces.organizations_in_account
   or workspaces.workspaces <> accounts.organizations
