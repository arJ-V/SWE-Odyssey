-- Support ops' weekly sanity check: tickets the backlog shows as open for more than 30 days.
select
    t.ticket_id,
    t.account_id,
    t.priority,
    t.created_at_utc
from {{ ref('stg_plover__tickets') }} as t
where t.solved_at_utc is null
  and t.created_at_utc < {{ dh_business_date() }} - interval 30 day
order by t.created_at_utc
