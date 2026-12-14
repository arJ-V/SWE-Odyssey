{#- The predicates of the filters a metric's registry entry declares (ADR 0004), for the WHERE clause
    of its mtr_ model. `alias` qualifies the columns when the model joins.
      exclude_internal   accounts that are ours today (dim_accounts.is_internal)
      exclude_staff      Siskin's staff and monitor users
      exclude_unmapped   rows without an account -#}
{% macro dh_metric_filters(metric, alias=none) -%}
    {%- set accounts = ref('dim_accounts') -%}
    {%- set col = (alias ~ '.') if alias else '' -%}
    {%- set filters = [] -%}
    {%- if execute -%}
        {%- set entries = graph.nodes.values() | selectattr('resource_type', 'equalto', 'model')
                          | selectattr('name', 'equalto', 'mtr_' ~ metric) | list -%}
        {%- if entries | length != 1 -%}
            {{ exceptions.raise_compiler_error("dh_metric_filters: metric '" ~ metric ~ "' has no registry entry") }}
        {%- endif -%}
        {%- set filters = entries[0].config.meta.get('filters', []) -%}
    {%- endif -%}
    (true
    {%- for name in filters %}
        {%- if name == 'exclude_internal' %}
        and {{ col }}account_id not in (select account_id from {{ accounts }} where is_internal)
        {%- elif name == 'exclude_staff' %}
        and not {{ col }}is_staff and not {{ col }}is_monitor
        {%- elif name == 'exclude_unmapped' %}
        and {{ col }}account_id <> 'UNMAPPED'
        {%- else -%}
        {{ exceptions.raise_compiler_error("dh_metric_filters: unknown filter '" ~ name ~ "' on metric '" ~ metric ~ "'") }}
        {%- endif %}
    {%- endfor %})
{%- endmacro %}
