{#- The business date: the latest day Tallybird delivered invoices (conventions C4). -#}
{% macro dh_business_date() -%}
    (select business_date from {{ ref('int_calendar__business_date') }})
{%- endmacro %}

{#- The first month finance has not closed (ADR 0005). -#}
{% macro dh_first_open_month() -%}
    (select min(month) from {{ ref('int_calendar__months') }} where not is_closed)
{%- endmacro %}
