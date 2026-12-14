-- The logo bridge (ADR 0010): paying customers at the month's opening, those gained (new and returned)
-- and lost, and the count at its close; with logo churn as lost over opening.
with months as (

    select month from {{ ref('int_movements__months') }}

),

counts as (

    select month, count(*) filter (where is_customer) as closing_logos
    from {{ ref('mart_movements__logo_months') }}
    group by month

),

movements as (

    select
        month,
        count(*) filter (where logo_movement = 'opening_balance') as opening_balance_logos,
        count(*) filter (where logo_movement = 'new') as new_logos,
        count(*) filter (where logo_movement = 'returned') as returned_logos,
        count(*) filter (where logo_movement = 'lost') as churned_logos,
        count(*) filter (where logo_movement = 'lost' and lost_reason = 'account_closed') as closed_account_logos
    from {{ ref('mart_movements__logo_movements') }}
    group by month

),

bridged as (

    select
        months.month,
        coalesce(lag(counts.closing_logos) over (order by months.month), 0) as opening_logos,
        coalesce(movements.opening_balance_logos, 0) as opening_balance_logos,
        coalesce(movements.new_logos, 0) as new_logos,
        coalesce(movements.returned_logos, 0) as returned_logos,
        coalesce(movements.churned_logos, 0) as churned_logos,
        coalesce(movements.closed_account_logos, 0) as closed_account_logos,
        coalesce(counts.closing_logos, 0) as closing_logos
    from months
    left join counts on counts.month = months.month
    left join movements on movements.month = months.month

)

select
    cast(month as date) as month,
    cast(opening_logos as bigint) as opening_logos,
    cast(opening_balance_logos as bigint) as opening_balance_logos,
    cast(new_logos as bigint) as new_logos,
    cast(returned_logos as bigint) as returned_logos,
    cast(churned_logos as bigint) as churned_logos,
    cast(closed_account_logos as bigint) as closed_account_logos,
    cast(closing_logos as bigint) as closing_logos,
    cast(round(churned_logos / nullif(opening_logos, 0), 4) as double) as logo_churn_rate
from bridged
