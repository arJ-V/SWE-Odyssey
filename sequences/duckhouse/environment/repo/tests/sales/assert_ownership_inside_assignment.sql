-- An owner holds an account only while the account is assigned to them: every instant of an ownership period
-- lies in territory periods that are assigned and name that owner. Returns each ownership period whose
-- covered time differs from its length.
with ownership as (

    select account_id, owner_email, valid_from, valid_to from {{ ref('mart_sales__ownership_periods') }}

),

territory as (

    select account_id, owner_email, valid_from, valid_to
    from {{ ref('mart_sales__territory_history') }}
    where coverage = 'assigned'

),

covered as (

    select
        ownership.account_id,
        ownership.valid_from,
        sum(epoch(least(territory.valid_to, ownership.valid_to) - greatest(territory.valid_from, ownership.valid_from)))
            as covered_seconds
    from ownership
    join territory
        on territory.account_id = ownership.account_id
        and territory.owner_email = ownership.owner_email
        and territory.valid_from < ownership.valid_to
        and ownership.valid_from < territory.valid_to
    group by ownership.account_id, ownership.valid_from

)

select ownership.*, covered.covered_seconds
from ownership
left join covered on covered.account_id = ownership.account_id and covered.valid_from = ownership.valid_from
where coalesce(covered.covered_seconds, 0) <> epoch(ownership.valid_to - ownership.valid_from)
