-- Logo cohorts (ADR 0010): accounts grouped by the month they first became paying customers, and how many
-- of each cohort pay in every month since. Accounts already paying in the first reporting month form its
-- cohort, whenever they really started: the warehouse has no earlier months.
with months as (

    select month, month_index from {{ ref('int_movements__months') }}

),

logos as (

    select month, account_id, is_customer from {{ ref('mart_movements__logo_months') }}

),

cohorts as (

    select account_id, min(month) as cohort_month
    from logos
    where is_customer
    group by account_id

),

sizes as (

    select cohort_month, count(*) as cohort_logos from cohorts group by cohort_month

),

retained as (

    select cohorts.cohort_month, logos.month, count(*) filter (where logos.is_customer) as retained_logos
    from cohorts
    join logos on logos.account_id = cohorts.account_id and logos.month >= cohorts.cohort_month
    group by cohorts.cohort_month, logos.month

)

select
    cast(retained.cohort_month as date) as cohort_month,
    cast(retained.month as date) as month,
    cast(current_month.month_index - start_month.month_index as integer) as months_since_start,
    cast(sizes.cohort_logos as bigint) as cohort_logos,
    cast(retained.retained_logos as bigint) as retained_logos,
    cast(round(retained.retained_logos / sizes.cohort_logos, 4) as double) as logo_retention
from retained
join sizes on sizes.cohort_month = retained.cohort_month
join months as start_month on start_month.month = retained.cohort_month
join months as current_month on current_month.month = retained.month
