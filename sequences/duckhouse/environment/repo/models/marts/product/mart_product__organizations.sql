-- Every Siskin organization with product events (ADR 0012): the account its events count for, when it was
-- first and last seen, its users and events, and whether that account is one the CRM holds today. An
-- organization whose account the CRM does not hold still counts (conventions C1: totals reconcile with the
-- vendor's), and this is where product looks such organizations up.
with events as (

    select * from {{ ref('mart_product__events') }}

),

accounts as (

    select account_id, account_name, segment from {{ ref('dim_accounts') }}

),

organizations as (

    select
        org_id,
        arg_max(account_id, event_at_utc) as account_id,
        min(event_at_utc) as first_seen_at_utc,
        max(event_at_utc) as last_seen_at_utc,
        count(distinct user_id) as users,
        count(*) as events,
        count(*) filter (where is_qualifying) as qualifying_events,
        count(distinct week_start) as weeks_with_events
    from events
    group by org_id

)

select
    organizations.org_id,
    organizations.account_id,
    accounts.account_name,
    accounts.segment,
    accounts.account_id is not null as is_crm_account,
    organizations.first_seen_at_utc,
    organizations.last_seen_at_utc,
    organizations.users,
    organizations.events,
    organizations.qualifying_events,
    organizations.weeks_with_events
from organizations
left join accounts on accounts.account_id = organizations.account_id
