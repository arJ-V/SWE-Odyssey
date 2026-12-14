-- ADR 0012: every event of Siskin's event catalog belongs to a product feature (int_product__features). An event
-- the catalog adds without a feature would fall out of adoption and the funnels without anyone noticing.
-- Returns each event that has none.
select event_name, feature
from {{ ref('int_product__features') }}
where feature = 'other'
