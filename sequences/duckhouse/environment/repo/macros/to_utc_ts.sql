{#- A vendor's time as a naive UTC timestamp, read by the clock the vendor writes it in (ADR 0002).
    Clocks are declared in the project variable dh_clocks:
      naive     wall-clock text 'YYYY-MM-DD HH:MM:SS' in the clock's zone
      iso       ISO 8601 text with an offset or Z (the instant is kept)
      epoch_s   seconds since 1970-01-01 UTC (number or text)
      epoch_ms  milliseconds since 1970-01-01 UTC (number or text) -#}
{% macro to_utc_ts(column, clock) -%}
    {%- set clocks = var('dh_clocks') -%}
    {%- if clock not in clocks -%}
        {{ exceptions.raise_compiler_error("to_utc_ts: unknown clock '" ~ clock ~ "' (dh_clocks has " ~ (clocks.keys() | list | join(', ')) ~ ")") }}
    {%- endif -%}
    {%- set spec = clocks[clock] -%}
    {%- if spec.format == 'naive' -%}
        timezone('UTC', timezone('{{ spec.zone }}', cast({{ column }} as timestamp)))
    {%- elif spec.format == 'iso' -%}
        timezone('UTC', cast({{ column }} as timestamptz))
    {%- elif spec.format == 'epoch_s' -%}
        timezone('UTC', to_timestamp(cast({{ column }} as bigint)))
    {%- elif spec.format == 'epoch_ms' -%}
        epoch_ms(cast({{ column }} as bigint))
    {%- else -%}
        {{ exceptions.raise_compiler_error("to_utc_ts: clock '" ~ clock ~ "' has an unknown format '" ~ spec.format ~ "'") }}
    {%- endif -%}
{%- endmacro %}
