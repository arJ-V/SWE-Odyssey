-- Metric tickets_opened: support tickets opened per account and month.
select
    date_trunc('month', occurred_at_utc)::date as period_start,
    account_id,
    count(distinct ticket_id) as value
from {{ ref('fct_ticket_events') }}
where event_type = 'created'
  and {{ dh_metric_filters('tickets_opened') }}
group by 1, 2
