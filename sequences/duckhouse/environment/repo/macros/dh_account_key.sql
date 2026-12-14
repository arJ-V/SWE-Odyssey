{#- A vendor's account number as our account key (conventions C1): Plover's '000123' and Siskin's 123
    both become 'RB-000123'. No number: 'UNMAPPED'. -#}
{% macro dh_account_key(column, vendor) -%}
    {%- if vendor not in ('plover', 'siskin') -%}
        {{ exceptions.raise_compiler_error("dh_account_key: no account numbers from vendor '" ~ vendor ~ "'") }}
    {%- endif -%}
    coalesce('RB-' || lpad(cast(cast({{ column }} as bigint) as varchar), 6, '0'), 'UNMAPPED')
{%- endmacro %}
