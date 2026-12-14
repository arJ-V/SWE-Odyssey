-- ADR 0010: each segment's logo bridge balances. Opening logos plus those gained, less those lost, plus
-- the accounts that moved in from other segments while paying (less those that moved out), are the closing
-- logos; and the segments together give the company's bridge. Returns each month and segment that does
-- not, and each month whose segments do not add up.
with segments as (

    select * from {{ ref('mart_movements__logo_bridge_by_segment') }}

),

company as (

    select month, opening_logos, closing_logos from {{ ref('mart_movements__logo_bridge') }}

),

per_segment as (

    select month, segment, 'segment does not balance' as problem
    from segments
    where opening_logos + opening_balance_logos + gained_logos - churned_logos + segment_moves_logos <> closing_logos

),

totals as (

    select
        company.month,
        'all' as segment,
        'segments do not add up to the company' as problem
    from company
    left join (
        select month, sum(opening_logos) as opening_logos, sum(closing_logos) as closing_logos
        from segments
        group by month
    ) as summed on summed.month = company.month
    where coalesce(summed.opening_logos, 0) <> company.opening_logos
       or coalesce(summed.closing_logos, 0) <> company.closing_logos

)

select * from per_segment
union all
select * from totals
