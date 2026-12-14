-- The onboarding steps each user reached (ADR 0012). A user's first event is step 1; the later steps are the
-- events int_product__features numbers as onboarding steps, reached in order and within 14 days of the first
-- event: a step counts only at or after the moment the step before it was reached, so a user who shared a
-- report before ever running a query has not reached "shared a report" until they share one after a query.
{%- set steps = [
    (2, 'viewed_a_dashboard'),
    (3, 'ran_a_query'),
    (4, 'created_a_report'),
    (5, 'shared_a_report'),
    (6, 'invited_a_teammate'),
] %}
with events as (

    select account_id, user_id, event_at_utc, onboarding_step
    from {{ ref('mart_product__events') }}

),

step_1 as (

    select account_id, user_id, min(event_at_utc) as reached_at_utc
    from events
    group by account_id, user_id

),

step_events as (

    select events.account_id, events.user_id, events.onboarding_step, events.event_at_utc
    from events
    join step_1
        on step_1.account_id = events.account_id
        and step_1.user_id = events.user_id
    where events.onboarding_step is not null
      and events.event_at_utc < step_1.reached_at_utc + interval 14 day

),
{% for step, name in steps %}
step_{{ step }} as (

    select previous.account_id, previous.user_id, min(step_events.event_at_utc) as reached_at_utc
    from step_{{ step - 1 }} as previous
    join step_events
        on step_events.account_id = previous.account_id
        and step_events.user_id = previous.user_id
        and step_events.onboarding_step = {{ step }}
        and step_events.event_at_utc >= previous.reached_at_utc
    group by previous.account_id, previous.user_id

),
{% endfor %}
reached as (

    select account_id, user_id, 1 as step, 'first_event' as step_name, reached_at_utc from step_1
    {%- for step, name in steps %}
    union all
    select account_id, user_id, {{ step }}, '{{ name }}', reached_at_utc from step_{{ step }}
    {%- endfor %}

)

select
    reached.account_id,
    reached.user_id,
    cast(reached.step as integer) as step,
    reached.step_name,
    reached.reached_at_utc,
    round(date_diff('minute', step_1.reached_at_utc, reached.reached_at_utc) / 60.0, 2) as hours_from_first_event,
    date_trunc('week', step_1.reached_at_utc)::date as cohort_week
from reached
join step_1
    on step_1.account_id = reached.account_id
    and step_1.user_id = reached.user_id
