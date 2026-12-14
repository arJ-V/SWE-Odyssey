-- Metric active_accounts: an account is active in a week when it has a qualifying product event.
with events as (

    select * from {{ ref('fct_product_events') }}
    where is_qualifying
      and {{ dh_metric_filters('active_accounts') }}

)

select
    date_trunc('week', event_at_utc)::date as period_start,
    account_id,
    count(distinct event_id) as qualifying_events,
    1 as value
from events
group by 1, 2
