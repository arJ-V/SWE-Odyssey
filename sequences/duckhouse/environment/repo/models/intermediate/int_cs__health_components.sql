-- The components of customer health and their weights, as customer success set them: product use weighs
-- most because it moves first; billing (MRR's direction), payments (what is overdue) and support (targets
-- missed on the account's tickets) follow. The weights add up to one. A health score is each component's
-- score (0 to 100) times its weight, summed (mart_cs__health_scores, mart_cs__health_monthly).
with components (component, weight, component_order, description) as (

    values
        ('product', 0.40, 1, 'How much and how broadly the account uses the product, and its direction.'),
        ('billing', 0.25, 2, 'Whether the account pays, and whether its MRR grows or falls.'),
        ('payments', 0.20, 3, 'What the account owes past its due dates, and credit holds.'),
        ('support', 0.15, 4, 'Service targets missed on its tickets, urgent tickets and escalations.')

)

select
    component,
    cast(weight as decimal(4, 2)) as weight,
    cast(component_order as integer) as component_order,
    description
from components
