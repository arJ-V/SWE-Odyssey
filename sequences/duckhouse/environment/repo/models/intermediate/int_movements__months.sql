-- The months revenue movements are reported for (ADR 0010): every reporting month, the month before it,
-- its position, and the instant its MRR is measured at. A month's MRR is what was in effect at its last
-- instant; for the month in progress, at the end of the business date (conventions C4), as the metric does.
with months as (

    select month, next_month_utc, is_closed, closed_on from {{ ref('int_calendar__months') }}

),

business as (

    select business_date from {{ ref('int_calendar__business_date') }}

),

measured as (

    select
        months.month,
        months.is_closed,
        months.closed_on,
        least(months.next_month_utc, cast(business.business_date + interval 1 day as timestamp)) as measured_at_utc
    from months
    cross join business

)

select
    month,
    cast(month - interval 1 month as date) as previous_month,
    cast(row_number() over (order by month) as integer) as month_index,
    row_number() over (order by month) = 1 as is_first_month,
    measured_at_utc,
    is_closed,
    closed_on
from measured
