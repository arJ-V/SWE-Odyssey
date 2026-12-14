{#- Layers build into schemas of their own name (staging, intermediate, marts, metrics, legacy,
    reference, audit), the same in every target. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}{{ target.schema }}{%- else -%}{{ custom_schema_name | trim }}{%- endif -%}
{%- endmacro %}
