-- Sales coverage at the end of the business date, per territory: the accounts assigned to it now
-- (mart_sales__territory_history's current periods), how many have no owner, the owners working it and the
-- most accounts one of them holds there, and the owner changes and releases of the last 90 days
-- (mart_sales__owner_changes). Sales operations reviews it before each quarter's territory planning.
with business as (

    select business_date, cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

current_periods as (

    select history.*
    from {{ ref('mart_sales__territory_history') }} as history
    where history.is_current

),

assigned as (

    select * from current_periods where coverage = 'assigned'

),

per_owner as (

    select territory, owner_email, count(*) as accounts
    from assigned
    where owner_email is not null
    group by territory, owner_email

),

recent_changes as (

    select
        changes.territory,
        count(*) filter (where changes.change_type = 'transferred') as transfers_90d,
        count(*) filter (where changes.change_type = 'released') as releases_90d,
        count(*) filter (where changes.change_type = 'assigned' and not changes.is_at_creation) as assignments_90d
    from {{ ref('mart_sales__owner_changes') }} as changes
    cross join business
    where changes.changed_at_utc >= business.business_end_utc - interval 90 day
      and changes.changed_at_utc < business.business_end_utc
    group by changes.territory

),

counts as (

    select
        territory,
        count(*) as assigned_accounts,
        count(*) filter (where owner_email is null) as unowned_accounts,
        count(distinct owner_email) as owners
    from assigned
    group by territory

),

largest as (

    select territory, max(accounts) as largest_owner_book from per_owner group by territory

),

territories as (

    select territory from {{ ref('int_sales__territories') }}
    union
    select territory from assigned

)

select
    territories.territory,
    coalesce(counts.assigned_accounts, 0) as assigned_accounts,
    coalesce(counts.unowned_accounts, 0) as unowned_accounts,
    coalesce(counts.owners, 0) as owners,
    coalesce(largest.largest_owner_book, 0) as largest_owner_book,
    coalesce(recent_changes.transfers_90d, 0) as transfers_90d,
    coalesce(recent_changes.assignments_90d, 0) as assignments_90d,
    coalesce(recent_changes.releases_90d, 0) as releases_90d
from territories
left join counts on counts.territory = territories.territory
left join largest on largest.territory = territories.territory
left join recent_changes on recent_changes.territory = territories.territory
