{#- C2 (ADR 0006): the half-open periods [valid_from, valid_to) of each key neither overlap nor run
    backwards. Returns each offending period. -#}
{% test dh_no_overlap(model, key, valid_from='valid_from', valid_to='valid_to') %}
with periods as (
    select
        {{ key }} as period_key,
        {{ valid_from }} as valid_from,
        {{ valid_to }} as valid_to,
        lead({{ valid_from }}) over (partition by {{ key }} order by {{ valid_from }}, {{ valid_to }}) as next_valid_from
    from {{ model }}
)

select period_key, valid_from, valid_to, next_valid_from
from periods
where next_valid_from < valid_to
   or valid_to <= valid_from
{% endtest %}
