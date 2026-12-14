-- The product's reporting days (ADR 0012): every day of the reporting months (int_calendar__months) up to
-- the business date (conventions C4), with its ISO week, its month, and how far it lies from the business
-- date. Trailing windows (the last 7 and 28 days) are counted on these days, never on the wall clock.
with bounds as (

    select
        min(month) as first_day,
        {{ dh_business_date() }} as last_day
    from {{ ref('int_calendar__months') }}

),

days as (

    select cast(series.day as date) as day
    from bounds,
        generate_series(bounds.first_day, bounds.last_day, interval 1 day) as series(day)

)

select
    days.day,
    date_trunc('week', days.day)::date as week_start,
    date_trunc('month', days.day)::date as month,
    isodow(days.day) as iso_weekday,
    isodow(days.day) >= 6 as is_weekend,
    date_diff('day', days.day, bounds.last_day) as days_before_business_date
from days
cross join bounds
