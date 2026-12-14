-- The onboarding funnel by weekly cohort (ADR 0012): for each cohort of users (the week of their first event)
-- and each onboarding step, how many users reached it within their 14 days, the conversion from the step
-- before and from the first, and the median time it took. A cohort's window is closed once its last user's
-- 14 days have passed by the business date; until then its later steps can still rise.
with steps as (

    select * from {{ ref('mart_product__onboarding_steps') }}

),

calendar as (

    select max(day) as business_date from {{ ref('int_product__days') }}

),

counts as (

    select
        cohort_week,
        step,
        min(step_name) as step_name,
        count(*) as users,
        round(median(hours_from_first_event), 2) as median_hours_from_first_event
    from steps
    group by cohort_week, step

)

select
    counts.cohort_week,
    counts.step,
    counts.step_name,
    counts.users,
    round(counts.users / nullif(lag(counts.users) over (partition by counts.cohort_week order by counts.step), 0), 4)
        as conversion_from_previous,
    round(counts.users / nullif(first_value(counts.users) over (partition by counts.cohort_week order by counts.step), 0), 4)
        as conversion_from_first,
    counts.median_hours_from_first_event,
    counts.cohort_week + interval 21 day <= calendar.business_date as is_window_closed
from counts
cross join calendar
