-- A breach is a target the ticket missed and nothing else: every ticket whose first-response or resolution
-- target is breached has exactly that breach row, every breach row is late (hours_late > 0), and a breach
-- that is met was met after it fell due. Returns each ticket and target where the two disagree.
with tickets as (

    select ticket_id, 'first_response' as target, first_response_sla as sla_state
    from {{ ref('mart_support__tickets') }}
    union all
    select ticket_id, 'resolution', resolution_sla
    from {{ ref('mart_support__tickets') }}

),

breaches as (

    select * from {{ ref('mart_support__sla_breaches') }}

)

select tickets.ticket_id, tickets.target, tickets.sla_state, breaches.hours_late
from tickets
left join breaches on breaches.ticket_id = tickets.ticket_id and breaches.target = tickets.target
where (tickets.sla_state = 'breached') <> (breaches.ticket_id is not null)
   or breaches.hours_late <= 0
   or breaches.met_at_utc <= breaches.due_at_utc
