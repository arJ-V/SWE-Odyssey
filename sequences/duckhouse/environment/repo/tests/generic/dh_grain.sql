{#- H3 (ADR 0003): no two rows of the model share the declared grain. Returns one row per repeated key
    with how many rows share it. -#}
{% test dh_grain(model, columns) %}
select
    {% for column in columns %}{{ column }}, {% endfor %}
    count(*) as n_rows
from {{ model }}
group by {% for column in columns %}{{ column }}{{ ", " if not loop.last }}{% endfor %}
having count(*) > 1
{% endtest %}
