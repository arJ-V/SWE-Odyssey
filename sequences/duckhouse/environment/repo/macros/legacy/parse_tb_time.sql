{% macro parse_tb_time(column) -%}
    strptime(cast({{ column }} as varchar), '%Y-%m-%d %H:%M:%S')
{%- endmacro %}
