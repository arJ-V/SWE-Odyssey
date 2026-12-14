-- When today's deferred revenue will be earned (ADR 0011): what is deferred at the end of the business
-- date, by the month it is earned in. The month in progress holds what is left of it. What a line has
-- earned by each month's start is rounded to the cent there, as the roll-forward does, so the months add
-- up to the deferred balance exactly.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}
    qualify month = max(month) over ()

),

lines as (

    select lines.*, months.measured_at_utc
    from {{ ref('int_deferred__service_lines') }} as lines
    cross join months
    where lines.issued_at_utc < months.measured_at_utc
      and lines.service_end_utc > months.measured_at_utc
      and lines.service_seconds > 0

),

slices as (

    select
        lines.line_id,
        lines.account_id,
        lines.amount_usd,
        lines.service_start_utc,
        lines.service_seconds,
        cast(slice.month_start as date) as recognition_month,
        greatest(cast(slice.month_start as timestamp), lines.measured_at_utc) as slice_from_utc,
        least(cast(slice.month_start + interval 1 month as timestamp), lines.service_end_utc) as slice_to_utc
    from lines,
        generate_series(
            date_trunc('month', lines.measured_at_utc), date_trunc('month', lines.service_end_utc), interval 1 month
        ) as slice(month_start)

),

earned as (

    select
        recognition_month,
        line_id,
        account_id,
        round(amount_usd * least(greatest(epoch(slice_to_utc - service_start_utc) / service_seconds, 0), 1), 2)
        - round(amount_usd * least(greatest(epoch(slice_from_utc - service_start_utc) / service_seconds, 0), 1), 2)
            as deferred_usd
    from slices
    where slice_to_utc > slice_from_utc

)

select
    recognition_month,
    cast(count(distinct line_id) as bigint) as lines,
    cast(count(distinct account_id) as bigint) as accounts,
    cast(sum(deferred_usd) as decimal(18, 2)) as deferred_usd
from earned
group by recognition_month
