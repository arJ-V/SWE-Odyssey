-- Feature retention (ADR 0012): per week and tracked feature, of the accounts that used the feature the week
-- before, how many used it again this week. A feature people try once and drop shows a low rate however many
-- accounts try it.
with weeks as (

    select week_start, previous_week_start, is_complete
    from {{ ref('int_product__weeks') }}
    where previous_week_start is not null

),

usage as (

    select week_start, account_id, feature from {{ ref('mart_product__feature_usage_weekly') }}

),

pairs as (

    select
        weeks.week_start,
        weeks.is_complete,
        previous_use.feature,
        previous_use.account_id,
        again.account_id is not null as used_again
    from weeks
    join usage as previous_use on previous_use.week_start = weeks.previous_week_start
    left join usage as again
        on again.week_start = weeks.week_start
        and again.account_id = previous_use.account_id
        and again.feature = previous_use.feature

)

select
    week_start,
    feature,
    is_complete,
    count(*) as accounts_previous_week,
    count(*) filter (where used_again) as accounts_retained,
    round(count(*) filter (where used_again) / count(*), 4) as feature_retention_rate
from pairs
group by week_start, feature, is_complete
