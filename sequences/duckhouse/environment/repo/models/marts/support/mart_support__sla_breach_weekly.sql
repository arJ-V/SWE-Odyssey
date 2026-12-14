-- Service-target attainment by the week a target fell due, per priority and target (first_response,
-- resolution): targets due that week, met on time, breached and still running, and the breach rate over the
-- targets that have an outcome. Unlike mart_support__sla_weekly (first response, by the week a ticket was
-- opened), a week here is final once its targets have all been met or missed.
with tickets as (

    select * from {{ ref('mart_support__tickets') }}

),

business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

targets as (

    select priority, 'first_response' as target, first_response_due_at_utc as due_at_utc, first_response_sla as sla_state
    from tickets
    union all
    select priority, 'resolution', resolution_due_at_utc, resolution_sla
    from tickets

),

due as (

    select targets.*
    from targets
    cross join business
    where targets.due_at_utc < business.business_end_utc

)

select
    date_trunc('week', due_at_utc)::date as week_start,
    priority,
    target,
    count(*) as targets_due,
    count(*) filter (where sla_state = 'met') as met,
    count(*) filter (where sla_state = 'breached') as breached,
    round(
        count(*) filter (where sla_state = 'breached')
        / nullif(count(*) filter (where sla_state in ('met', 'breached')), 0),
        4
    ) as breach_rate
from due
group by 1, 2, 3
