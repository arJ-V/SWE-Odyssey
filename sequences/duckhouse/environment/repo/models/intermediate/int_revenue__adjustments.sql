-- Adjustments booked into the first open month: invoices of closed months that Tallybird first
-- delivered after the latest close, which no signed month holds yet.
with months as (

    select * from {{ ref('int_calendar__months') }}

),

latest_close as (

    select max(closed_on) as closed_on from months where is_closed

),

late_lines as (

    select lines.account_id, lines.amount_usd
    from {{ ref('int_revenue__lines') }} as lines
    join months on months.month = lines.month and months.is_closed
    where lines.first_drop_dt > (select closed_on from latest_close)

)

select
    {{ dh_first_open_month() }} as month,
    account_id,
    'prior_period_adjustment' as line_source,
    cast(sum(amount_usd) as decimal(18, 2)) as net_revenue_usd
from late_lines
group by account_id
