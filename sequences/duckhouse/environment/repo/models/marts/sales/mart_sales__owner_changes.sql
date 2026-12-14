-- Every change of an account's owner, as sales operations made it in the CRM: the instant, the owner before
-- and after (empty for none), and what kind of change it was: assigned (the account gained an owner),
-- transferred (from one owner to another), unowned (the owner was cleared) or released (the account left
-- the CRM with an owner). Read by the coverage page and by customer health's churn risk (an account that
-- changed hands recently).
with periods as (

    select account_id, valid_from, owner_email, ended_by, valid_to
    from {{ ref('mart_sales__ownership_periods') }}

),

territory as (

    select account_id, valid_from, valid_to, territory from {{ ref('mart_sales__territory_history') }}

),

starts as (

    -- An owner taking an account: from nobody, or from the owner whose period ended there.
    select
        periods.account_id,
        periods.valid_from as changed_at_utc,
        previous.owner_email as from_owner_email,
        periods.owner_email as to_owner_email
    from periods
    left join periods as previous
        on previous.account_id = periods.account_id
        and previous.valid_to = periods.valid_from

),

ends as (

    -- An owner losing an account with nobody taking it.
    select account_id, valid_to as changed_at_utc, owner_email as from_owner_email, null as to_owner_email, ended_by
    from periods
    where ended_by in ('unowned', 'released')

),

changes as (

    select account_id, changed_at_utc, from_owner_email, to_owner_email,
        case when from_owner_email is null then 'assigned' else 'transferred' end as change_type
    from starts
    union all
    select account_id, changed_at_utc, from_owner_email, to_owner_email, ended_by as change_type
    from ends

),

first_periods as (

    select account_id, min(valid_from) as created_at_utc from territory group by account_id

)

select
    changes.account_id,
    changes.changed_at_utc,
    changes.from_owner_email,
    changes.to_owner_email,
    changes.change_type,
    territory.territory,
    changes.changed_at_utc = first_periods.created_at_utc as is_at_creation
from changes
join first_periods on first_periods.account_id = changes.account_id
left join territory
    on territory.account_id = changes.account_id
    and territory.valid_from <= changes.changed_at_utc
    and changes.changed_at_utc < territory.valid_to
