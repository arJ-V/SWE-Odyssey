-- Sessions per account and week (ADR 0012), for engagement and customer health: how many sessions the
-- account's users had, how many minutes they spent, and how many of the sessions got something done. A
-- session belongs to the week it started.
with sessions as (

    select * from {{ ref('mart_product__sessions') }}

)

select
    week_start,
    account_id,
    count(*) as sessions,
    count(distinct user_id) as users_with_sessions,
    round(sum(duration_seconds) / 60.0, 1) as session_minutes,
    median(duration_seconds) as median_session_seconds,
    count(*) filter (where is_bounce) as bounced_sessions,
    count(*) filter (where is_qualifying_session) as qualifying_sessions,
    round(count(*) filter (where is_bounce) / count(*), 4) as bounce_rate
from sessions
group by week_start, account_id
