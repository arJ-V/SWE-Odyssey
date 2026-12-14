-- Who owned each account when: one period per account and owner while the account was assigned
-- (mart_sales__territory_history), from the moment the owner took it to the moment it went to another
-- owner, lost its owner or was released. An account with no owner, or released, is in nobody's book, so
-- an account's ownership periods may have gaps; the periods of one account never overlap. How a period
-- ended: transferred (another owner took it), unowned (the CRM cleared the owner), released (the account left
-- the CRM) or open (it lasts).
with territory as (

    select
        *,
        case when coverage = 'assigned' then owner_email end as holder
    from {{ ref('mart_sales__territory_history') }}

),

flagged as (

    select
        *,
        case
            when holder is not distinct from lag(holder) over by_time then 0
            else 1
        end as is_change
    from territory
    window by_time as (partition by account_id order by valid_from)

),

grouped as (

    select *, sum(is_change) over (partition by account_id order by valid_from) as island
    from flagged

),

islands as (

    select
        account_id,
        island,
        any_value(holder) as owner_email,
        min(valid_from) as valid_from,
        max(valid_to) as valid_to,
        arg_min(territory, valid_from) as territory_at_start,
        arg_max(territory, valid_from) as territory_at_end
    from grouped
    group by account_id, island

),

next_states as (

    select
        islands.*,
        lead(owner_email) over (partition by account_id order by valid_from) as next_owner_email,
        lead(valid_from) over (partition by account_id order by valid_from) as next_valid_from
    from islands

),

released as (

    select account_id, valid_from from {{ ref('mart_sales__territory_history') }} where coverage = 'released'

),

business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

)

select
    next_states.account_id,
    next_states.owner_email,
    next_states.valid_from,
    next_states.valid_to,
    next_states.territory_at_start,
    next_states.territory_at_end,
    case
        when next_states.next_valid_from is null then 'open'
        when released.account_id is not null then 'released'
        when next_states.next_owner_email is null then 'unowned'
        else 'transferred'
    end as ended_by,
    round(
        epoch(least(next_states.valid_to, business.business_end_utc) - next_states.valid_from) / 86400.0, 1
    ) as days_held
from next_states
cross join business
left join released
    on released.account_id = next_states.account_id
    and released.valid_from = next_states.valid_to
where next_states.owner_email is not null
