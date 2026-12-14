-- Each account's territory and owner over time, from the account history (dim_accounts__history, ADR 0006):
-- periods per account with its territory (int_sales__territories: the account's region and its segment
-- then), its owner, its status in the CRM and its coverage. An account is `assigned` to its owner and
-- territory for as long as the CRM holds it; once it leaves the CRM it is `released`, and no owner's book
-- or territory carries it any more.
--
-- The periods follow the history's own: a new period starts when the territory, the owner, the status or
-- the coverage changes, and ends where the next one starts, so an account's periods cover every instant
-- from its creation on without a gap (ADR 0006; tests/sales/assert_territory_history_has_no_gaps.sql).
-- Ownership periods, owner changes, books, territories and quota credit all read accounts from here.
with history as (

    select account_id, valid_from, valid_to, status, segment, owner_email
    from {{ ref('dim_accounts__history') }}

),

regions as (

    select account_id, region from {{ ref('int_sales__account_regions') }}

),

territories as (

    select territory, region, segment from {{ ref('int_sales__territories') }}

),

states as (

    select
        history.account_id,
        history.valid_from,
        history.valid_to,
        coalesce(territories.territory, 'unassigned') as territory,
        coalesce(regions.region, 'Other') as region,
        history.segment,
        history.owner_email,
        history.status,
        case history.status when 'deleted' then 'released' else 'assigned' end as coverage
    from history
    left join regions on regions.account_id = history.account_id
    left join territories
        on territories.region = coalesce(regions.region, 'Other')
        and territories.segment = history.segment

),

compared as (

    select
        *,
        row_number() over by_time as nth,
        lag(territory) over by_time as prev_territory,
        lag(owner_email) over by_time as prev_owner_email,
        lag(status) over by_time as prev_status,
        lag(coverage) over by_time as prev_coverage
    from states
    window by_time as (partition by account_id order by valid_from)

),

starts as (

    select account_id, valid_from, territory, region, segment, owner_email, status, coverage
    from compared
    where nth = 1
       or territory is distinct from prev_territory
       or owner_email is distinct from prev_owner_email
       or status is distinct from prev_status
       or coverage is distinct from prev_coverage

),

ends as (

    select account_id, max(valid_to) as last_valid_to from history group by account_id

)

select
    starts.account_id,
    starts.valid_from,
    coalesce(
        lead(starts.valid_from) over (partition by starts.account_id order by starts.valid_from),
        ends.last_valid_to
    ) as valid_to,
    starts.territory,
    starts.region,
    starts.segment,
    starts.owner_email,
    starts.status,
    starts.coverage,
    lead(starts.valid_from) over (partition by starts.account_id order by starts.valid_from) is null as is_current
from starts
join ends on ends.account_id = starts.account_id
