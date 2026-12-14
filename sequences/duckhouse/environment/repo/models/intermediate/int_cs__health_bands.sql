-- The bands customer success reads a health score in: half-open ranges [min_score, max_score) of the 0 to
-- 100 score. at_risk accounts get a call from their owner within the week; watch accounts are reviewed in
-- the monthly book review; healthy accounts are where expansion is looked for.
with bands (health_band, min_score, max_score, band_order) as (

    values
        ('at_risk', 0, 40, 1),
        ('watch', 40, 70, 2),
        ('healthy', 70, 101, 3)

)

select
    health_band,
    cast(min_score as decimal(5, 1)) as min_score,
    cast(max_score as decimal(5, 1)) as max_score,
    cast(band_order as integer) as band_order
from bands
