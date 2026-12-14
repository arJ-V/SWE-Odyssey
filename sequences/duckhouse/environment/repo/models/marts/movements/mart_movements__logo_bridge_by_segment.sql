-- The logo bridge per sales segment (ADR 0010): paying customers at each month's opening and close, and
-- those gained and lost, under the segment the account history gave each account at the month's end. An
-- account that changes segment while paying leaves one segment's count and joins another's without being
-- gained or lost: segment_moves_logos carries it, so each segment's bridge balances.
with logos as (

    select
        month,
        account_id,
        coalesce(segment, 'Unassigned') as segment,
        is_customer,
        lag(is_customer) over (partition by account_id order by month) as was_customer,
        lag(coalesce(segment, 'Unassigned')) over (partition by account_id order by month) as previous_segment
    from {{ ref('mart_movements__logo_months') }}

),

movements as (

    select month, account_id, logo_movement from {{ ref('mart_movements__logo_movements') }}

),

closing as (

    select month, segment, count(*) filter (where is_customer) as closing_logos
    from logos
    group by month, segment

),

opening as (

    select month, previous_segment as segment, count(*) as opening_logos
    from logos
    where was_customer
    group by month, previous_segment

),

gains as (

    select
        logos.month,
        logos.segment,
        count(*) filter (where movements.logo_movement = 'opening_balance') as opening_balance_logos,
        count(*) filter (where movements.logo_movement in ('new', 'returned')) as gained_logos
    from logos
    join movements on movements.month = logos.month and movements.account_id = logos.account_id
    group by logos.month, logos.segment

),

-- A lost logo leaves the segment it was counted in at the opening.
losses as (

    select logos.month, logos.previous_segment as segment, count(*) as churned_logos
    from logos
    join movements on movements.month = logos.month and movements.account_id = logos.account_id
    where movements.logo_movement = 'lost'
    group by logos.month, logos.previous_segment

),

segment_moves as (

    select month, segment, sum(n) as segment_moves_logos
    from (
        select month, segment, 1 as n from logos
        where was_customer and is_customer and segment <> previous_segment
        union all
        select month, previous_segment as segment, -1 as n from logos
        where was_customer and is_customer and segment <> previous_segment
    ) as moved
    group by month, segment

),

keys as (

    select month, segment from closing
    union
    select month, segment from opening

)

select
    cast(keys.month as date) as month,
    keys.segment,
    cast(coalesce(opening.opening_logos, 0) as bigint) as opening_logos,
    cast(coalesce(gains.opening_balance_logos, 0) as bigint) as opening_balance_logos,
    cast(coalesce(gains.gained_logos, 0) as bigint) as gained_logos,
    cast(coalesce(losses.churned_logos, 0) as bigint) as churned_logos,
    cast(coalesce(segment_moves.segment_moves_logos, 0) as bigint) as segment_moves_logos,
    cast(coalesce(closing.closing_logos, 0) as bigint) as closing_logos
from keys
left join opening on opening.month = keys.month and opening.segment = keys.segment
left join closing on closing.month = keys.month and closing.segment = keys.segment
left join gains on gains.month = keys.month and gains.segment = keys.segment
left join losses on losses.month = keys.month and losses.segment = keys.segment
left join segment_moves on segment_moves.month = keys.month and segment_moves.segment = keys.segment
