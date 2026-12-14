-- Support's service targets per ticket priority. The first-response target is the desk's published SLA
-- (seed plover_priority_sla, the one mart_support__sla_weekly reports); the resolution target and the
-- escalation point are the support handbook's: a ticket is solved within `solve_target_hours` of its opening,
-- and a ticket still unsolved `escalate_after_hours` after opening goes to the duty lead. Hours are elapsed
-- hours, not business hours: the desk is staffed around the clock.
with published as (

    select priority, cast(first_response_hours as integer) as reply_hours
    from {{ ref('plover_priority_sla') }}

),

handbook (priority, resolution_hours, escalate_after_hours, priority_rank) as (

    values
        ('urgent', 24, 8, 1),
        ('high', 72, 36, 2),
        ('normal', 120, 72, 3),
        ('low', 240, 168, 4)

)

select
    published.priority,
    published.reply_hours as first_reply_target_hours,
    cast(handbook.resolution_hours as integer) as solve_target_hours,
    cast(handbook.escalate_after_hours as integer) as escalate_after_hours,
    cast(coalesce(handbook.priority_rank, 9) as integer) as priority_rank
from published
left join handbook on handbook.priority = published.priority
