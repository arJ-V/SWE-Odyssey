-- Who held each ticket when: one period per assignment, until the next assignment or the solve.
with events as (

    select * from {{ ref('stg_plover__ticket_events') }}
    {{ dh_latest('ticket_event_id', '_drop_dt desc, _batch_id desc') }}

),

assignments as (

    select ticket_id, assignee, occurred_at_utc as valid_from
    from events
    where event_type = 'assigned'

),

solves as (

    select ticket_id, min(occurred_at_utc) as solved_at_utc
    from events
    where event_type = 'solved'
    group by ticket_id

)

select
    assignments.ticket_id,
    assignments.assignee,
    assignments.valid_from,
    coalesce(
        lead(assignments.valid_from) over (partition by assignments.ticket_id order by assignments.valid_from),
        solves.solved_at_utc,
        timestamp '9999-12-31 00:00:00'
    ) as valid_to
from assignments
left join solves on solves.ticket_id = assignments.ticket_id
