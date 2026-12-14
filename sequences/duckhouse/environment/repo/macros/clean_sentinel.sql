{#- NULL where a vendor wrote one of its "nothing" values for this kind of column, otherwise the value
    unchanged. The values live in the project variable dh_sentinels, by vendor and kind (ADR 0002). -#}
{% macro clean_sentinel(column, vendor, kind) -%}
    {%- set sentinels = var('dh_sentinels') -%}
    {%- if vendor not in sentinels or kind not in sentinels[vendor] -%}
        {{ exceptions.raise_compiler_error("clean_sentinel: no sentinels of kind '" ~ kind ~ "' for vendor '" ~ vendor ~ "'") }}
    {%- endif -%}
    case when cast({{ column }} as varchar) in (
        {%- for value in sentinels[vendor][kind] -%}'{{ value }}'{{ ", " if not loop.last }}{%- endfor -%}
    ) then null else {{ column }} end
{%- endmacro %}
