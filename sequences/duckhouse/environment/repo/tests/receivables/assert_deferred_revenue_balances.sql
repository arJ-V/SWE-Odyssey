-- ADR 0011: deferred revenue balances. Per account and month, closing is opening plus billed less
-- recognized, and a month opens where the month before closed; what is deferred at the end of the business
-- date is what the waterfall spreads over the months to come. Returns what does not.
with deferred as (

    select * from {{ ref('mart_receivables__deferred_revenue') }}

),

months as (

    select month, previous_month from {{ ref('int_movements__months') }}

),

unbalanced as (

    select deferred.month, deferred.account_id, 'roll-forward' as failure
    from deferred
    join months on months.month = deferred.month
    left join deferred as previous
        on previous.account_id = deferred.account_id and previous.month = months.previous_month
    where deferred.opening_deferred_usd + deferred.billed_usd - deferred.recognized_usd <> deferred.closing_deferred_usd
       or (months.previous_month >= (select min(month) from months)
           and deferred.opening_deferred_usd <> coalesce(previous.closing_deferred_usd, 0))

),

waterfall as (

    select
        (select max(month) from months) as month,
        null as account_id,
        'waterfall' as failure
    where (select coalesce(sum(deferred_usd), 0) from {{ ref('mart_receivables__deferred_waterfall') }})
       <> (select coalesce(sum(closing_deferred_usd), 0) from deferred where month = (select max(month) from months))

)

select * from unbalanced
union all
select * from waterfall
