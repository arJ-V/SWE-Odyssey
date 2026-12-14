-- The product's reporting weeks (ADR 0012): the ISO weeks of int_product__days, Monday to Sunday (UTC,
-- conventions C2). The business date's week is reported as far as it goes and is not complete until its
-- Sunday is a reporting day; rates over weeks (retention, lifecycle) say which weeks they used.
with days as (

    select * from {{ ref('int_product__days') }}

)

select
    week_start,
    cast(week_start + interval 6 day as date) as week_end,
    date_trunc('month', week_start)::date as month,
    count(*) as days_reported,
    count(*) = 7 as is_complete,
    min(days_before_business_date) as days_before_business_date,
    cast(row_number() over (order by week_start) as integer) as week_index,
    cast(lag(week_start) over (order by week_start) as date) as previous_week_start
from days
group by week_start
