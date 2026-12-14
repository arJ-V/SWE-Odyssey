-- Product's weekly active accounts (metric active_accounts).
select
    period_start as week_start,
    count(distinct account_id) as active_accounts,
    sum(qualifying_events) as qualifying_events
from {{ ref('mtr_active_accounts') }}
group by period_start
