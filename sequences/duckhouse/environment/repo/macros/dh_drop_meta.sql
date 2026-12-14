{#- Where a staging row came from: the drop's date (its dt= partition), the batch (the file's name
    without extension) and the file. Every staging model selects these (ADR 0002). Files that are not
    partitioned by day (finance's close) pass dt_column=none. -#}
{% macro dh_drop_meta(dt_column='dt') -%}
    {% if dt_column %}cast({{ dt_column }} as date){% else %}cast(null as date){% endif %} as _drop_dt,
    regexp_extract(filename, '([^/]+)\.[A-Za-z]+$', 1) as _batch_id,
    filename as _source_file
{%- endmacro %}
