-- Deferred revenue per line and month (ADR 0011): what was deferred at the month's start, billed in the
-- month, earned in it and still deferred at the instant the month is measured at. A line is earned evenly
-- over its service period, and only once it is billed. What a line has earned by an instant is rounded to
-- the cent there, so a month's movements add up exactly: closing = opening + billed - recognized.
with months as (

    select month, cast(month as timestamp) as starts_at_utc, measured_at_utc from {{ ref('int_movements__months') }}

),

lines as (

    select * from {{ ref('int_deferred__service_lines') }}

),

instants as (

    select
        months.month,
        lines.line_id,
        lines.account_id,
        lines.plan_code,
        lines.amount_usd,
        lines.issued_at_utc >= months.starts_at_utc as billed_in_month,
        {%- for column, instant in [('earned_at_start_usd', 'months.starts_at_utc'), ('earned_at_end_usd', 'months.measured_at_utc')] %}
        case
            when lines.issued_at_utc >= {{ instant }} then 0
            when lines.service_seconds = 0 then case when {{ instant }} >= lines.service_start_utc then lines.amount_usd else 0 end
            else round(
                lines.amount_usd
                * least(greatest(epoch({{ instant }} - lines.service_start_utc) / lines.service_seconds, 0), 1),
                2)
        end as {{ column }}{{ ',' if not loop.last }}
        {%- endfor %}
    from months
    join lines on lines.issued_at_utc < months.measured_at_utc

),

movements as (

    select
        month,
        line_id,
        account_id,
        plan_code,
        case when billed_in_month then 0 else amount_usd - earned_at_start_usd end as opening_deferred_usd,
        case when billed_in_month then amount_usd else 0 end as billed_usd,
        earned_at_end_usd - earned_at_start_usd as recognized_usd,
        amount_usd - earned_at_end_usd as closing_deferred_usd
    from instants

)

select
    month,
    line_id,
    account_id,
    plan_code,
    cast(opening_deferred_usd as decimal(18, 2)) as opening_deferred_usd,
    cast(billed_usd as decimal(18, 2)) as billed_usd,
    cast(recognized_usd as decimal(18, 2)) as recognized_usd,
    cast(closing_deferred_usd as decimal(18, 2)) as closing_deferred_usd
from movements
where opening_deferred_usd <> 0 or billed_usd <> 0 or recognized_usd <> 0 or closing_deferred_usd <> 0
