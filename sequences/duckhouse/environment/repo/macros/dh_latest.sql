{#- Keep one row per partition: the first by order_by. -#}
{% macro dh_latest(partition_by, order_by) -%}
    qualify row_number() over (partition by {{ partition_by }} order by {{ order_by }}) = 1
{%- endmacro %}
