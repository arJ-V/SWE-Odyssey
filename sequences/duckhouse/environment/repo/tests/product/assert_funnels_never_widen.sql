-- ADR 0012: a funnel step is reached only after the step before it, so no step holds more users (or sessions)
-- than the step before. Returns each step of either funnel that does.
select 'onboarding' as funnel, cohort_week as week_start, step, users as reached
from {{ ref('mart_product__activation_funnel') }}
qualify users > lag(users) over (partition by cohort_week order by step)
     or step <> row_number() over (partition by cohort_week order by step)
union all
select 'session', week_start, step, sessions
from {{ ref('mart_product__session_funnel') }}
qualify sessions > lag(sessions) over (partition by week_start order by step)
     or step <> row_number() over (partition by week_start order by step)
