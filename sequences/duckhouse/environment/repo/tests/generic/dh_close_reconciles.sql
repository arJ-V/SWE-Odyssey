{#- H5 (ADR 0005): every closed number is reconciled, account by account.
      - the model's closed months hold exactly what finance signed (close_model);
      - the model's first open month carries prior_period_adjustment rows equal to what we compute
        today for the closed months (computed_model) minus what was signed for them.
    A model without a line_source column has booked nothing. Returns one row per account that does not
    reconcile, with the four totals. -#}
{% test dh_close_reconciles(model, close_model, computed_model, value='net_revenue_usd') %}
{%- set has_line_source = false -%}
{%- if execute -%}
    {%- set names = adapter.get_columns_in_relation(model) | map(attribute='name') | map('lower') | list -%}
    {%- set has_line_source = 'line_source' in names -%}
{%- endif %}
with months as (
    select month, is_closed from {{ ref('int_calendar__months') }}
),

first_open as (
    select min(month) as month from months where not is_closed
),

signed as (
    select c.account_id, sum(c.{{ value }}) as amount
    from {{ close_model }} as c
    join months as m on m.month = c.month and m.is_closed
    group by 1
),

computed as (
    select c.account_id, sum(c.{{ value }}) as amount
    from {{ computed_model }} as c
    join months as m on m.month = c.month and m.is_closed
    group by 1
),

served as (
    select t.account_id, sum(t.{{ value }}) as amount
    from {{ model }} as t
    join months as m on m.month = t.month and m.is_closed
    group by 1
),

booked as (
{%- if has_line_source %}
    select t.account_id, sum(t.{{ value }}) as amount
    from {{ model }} as t
    where t.line_source = 'prior_period_adjustment'
      and t.month = (select month from first_open)
    group by 1
{%- else %}
    select cast(null as varchar) as account_id, cast(0 as decimal(18, 2)) as amount
    where false
{%- endif %}
),

accounts as (
    select account_id from signed
    union select account_id from computed
    union select account_id from served
    union select account_id from booked
)

select
    a.account_id,
    coalesce(c.amount, 0) as computed,
    coalesce(s.amount, 0) as signed,
    coalesce(v.amount, 0) as served,
    coalesce(b.amount, 0) as booked
from accounts as a
left join computed as c on c.account_id = a.account_id
left join signed as s on s.account_id = a.account_id
left join served as v on v.account_id = a.account_id
left join booked as b on b.account_id = a.account_id
where coalesce(v.amount, 0) <> coalesce(s.amount, 0)
   or coalesce(b.amount, 0) <> coalesce(c.amount, 0) - coalesce(s.amount, 0)
{% endtest %}
