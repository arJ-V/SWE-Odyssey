-- Weekly user retention by cohort (ADR 0012). A user's cohort is the week of their first event; for each
-- cohort and each week since (0 is the cohort's own week), the users of the cohort active that week. Only
-- weeks up to the business date's week are shown; the business date's own week is marked as not complete, so a
-- dashboard can leave its still-rising numbers out.
with weeks as (

    select week_start, week_index, is_complete from {{ ref('int_product__weeks') }}

),

user_weeks as (

    select week_start, account_id, user_id from {{ ref('mart_product__user_weeks') }}

),

cohorts as (

    select account_id, user_id, min(week_start) as cohort_week
    from user_weeks
    group by account_id, user_id

),

sizes as (

    select cohort_week, count(*) as cohort_users
    from cohorts
    group by cohort_week

),

grid as (

    select
        sizes.cohort_week,
        sizes.cohort_users,
        later.week_start,
        later.week_index - cohort_weeks.week_index as weeks_since_first,
        later.is_complete
    from sizes
    join weeks as cohort_weeks on cohort_weeks.week_start = sizes.cohort_week
    join weeks as later on later.week_start >= sizes.cohort_week

),

retained as (

    select cohorts.cohort_week, user_weeks.week_start, count(*) as retained_users
    from cohorts
    join user_weeks
        on user_weeks.account_id = cohorts.account_id
        and user_weeks.user_id = cohorts.user_id
    group by cohorts.cohort_week, user_weeks.week_start

)

select
    grid.cohort_week,
    cast(grid.weeks_since_first as integer) as weeks_since_first,
    grid.week_start,
    grid.is_complete,
    grid.cohort_users,
    coalesce(retained.retained_users, 0) as retained_users,
    round(coalesce(retained.retained_users, 0) / grid.cohort_users, 4) as retention_rate
from grid
left join retained
    on retained.cohort_week = grid.cohort_week
    and retained.week_start = grid.week_start
