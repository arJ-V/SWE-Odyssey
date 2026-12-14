-- The report loop within sessions, per week (ADR 0012): of the week's sessions, how many ran a query, then
-- created a report, then shared one, each step after the step before it in the same session. Events reach
-- their session through the key the fact gives an event. A session belongs to the week it started.
{%- set steps = [(2, 'ran_a_query'), (3, 'created_a_report'), (4, 'shared_a_report')] %}
with events as (

    select event_id, event_at_utc, session_step from {{ ref('mart_product__events') }}

),

event_sessions as (

    select event_id, event_at_utc, session_id, event_seq from {{ ref('mart_product__event_sessions') }}

),

step_events as (

    select event_sessions.session_id, event_sessions.event_seq, events.session_step
    from events
    join event_sessions
        on event_sessions.event_id = events.event_id
        and event_sessions.event_at_utc = events.event_at_utc
    where events.session_step is not null

),

step_1 as (

    select session_id, week_start, 0 as event_seq
    from {{ ref('mart_product__sessions') }}

),
{% for step, name in steps %}
step_{{ step }} as (

    select previous.session_id, previous.week_start, min(step_events.event_seq) as event_seq
    from step_{{ step - 1 }} as previous
    join step_events
        on step_events.session_id = previous.session_id
        and step_events.session_step = {{ step }}
        and step_events.event_seq > previous.event_seq
    group by previous.session_id, previous.week_start

),
{% endfor %}
reached as (

    select week_start, 1 as step, 'session' as step_name, count(*) as sessions from step_1 group by week_start
    {%- for step, name in steps %}
    union all
    select week_start, {{ step }}, '{{ name }}', count(*) from step_{{ step }} group by week_start
    {%- endfor %}

),

weeks as (

    select week_start, is_complete from {{ ref('int_product__weeks') }}

)

select
    reached.week_start,
    cast(reached.step as integer) as step,
    reached.step_name,
    weeks.is_complete,
    reached.sessions,
    round(reached.sessions / nullif(lag(reached.sessions) over (partition by reached.week_start order by reached.step), 0), 4)
        as conversion_from_previous,
    round(reached.sessions / nullif(first_value(reached.sessions) over (partition by reached.week_start order by reached.step), 0), 4)
        as conversion_from_session
from reached
join weeks on weeks.week_start = reached.week_start
