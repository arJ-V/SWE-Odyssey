-- Periods of each account's segment, owner, billing reference and status, derived from the CRM's
-- daily exports (ADR 0006). A period starts at the edit that made it (updated_at) or, when the account
-- left the export, at the first extraction that missed it.
with snapshots as (

    select * from {{ ref('stg_rookbook__accounts') }}

),

extractions as (

    select distinct _drop_dt, extracted_at_utc from snapshots

),

first_seen as (

    select account_id, min(_drop_dt) as first_drop_dt from snapshots group by account_id

),

grid as (

    select first_seen.account_id, extractions._drop_dt, extractions.extracted_at_utc
    from first_seen
    join extractions on extractions._drop_dt >= first_seen.first_drop_dt

),

states as (

    select
        grid.account_id,
        grid._drop_dt,
        case when snapshots.account_id is null then 'deleted' else 'active' end as status,
        snapshots.segment,
        snapshots.owner_email,
        snapshots.billing_ref,
        snapshots.created_at_utc,
        case when snapshots.account_id is null then grid.extracted_at_utc else snapshots.updated_at_utc end as changed_at_utc
    from grid
    left join snapshots
        on snapshots.account_id = grid.account_id
        and snapshots._drop_dt = grid._drop_dt

),

carried as (

    select
        account_id,
        _drop_dt,
        status,
        created_at_utc,
        changed_at_utc,
        case when status = 'deleted' then last_value(segment ignore nulls) over history else segment end as segment,
        case when status = 'deleted' then last_value(owner_email ignore nulls) over history else owner_email end as owner_email,
        case when status = 'deleted' then last_value(billing_ref ignore nulls) over history else billing_ref end as billing_ref
    from states
    window history as (partition by account_id order by _drop_dt rows between unbounded preceding and current row)

),

compared as (

    select
        *,
        row_number() over by_day as nth,
        lag(status) over by_day as prev_status,
        lag(segment) over by_day as prev_segment,
        lag(owner_email) over by_day as prev_owner_email,
        lag(billing_ref) over by_day as prev_billing_ref
    from carried
    window by_day as (partition by account_id order by _drop_dt)

),

starts as (

    select
        account_id,
        case when nth = 1 then created_at_utc else changed_at_utc end as valid_from,
        status,
        segment,
        owner_email,
        billing_ref
    from compared
    where nth = 1
       or status is distinct from prev_status
       or segment is distinct from prev_segment
       or owner_email is distinct from prev_owner_email
       or billing_ref is distinct from prev_billing_ref

)

select
    account_id,
    valid_from,
    coalesce(
        lead(valid_from) over (partition by account_id order by valid_from),
        timestamp '9999-12-31 00:00:00'
    ) as valid_to,
    status,
    segment,
    owner_email,
    billing_ref
from starts
