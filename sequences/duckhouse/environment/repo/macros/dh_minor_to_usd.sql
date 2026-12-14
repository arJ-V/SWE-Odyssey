{#- Minor units (every currency we bill in has exponent 2) to USD at a rate in USD per unit, as
    decimal(18,2) (conventions C3). -#}
{% macro dh_minor_to_usd(amount_minor, usd_per_unit) -%}
    cast(cast({{ amount_minor }} as decimal(18, 0)) * {{ usd_per_unit }} * 0.01 as decimal(18, 2))
{%- endmacro %}
