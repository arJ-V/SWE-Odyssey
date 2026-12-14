-- Sales territories: a region (seed country_regions, plus Other for a country it does not list) crossed
-- with a sales segment. A territory's code is the region and the segment's short code (EMEA-ENT); an
-- account whose segment is not one sales covers (our own accounts, or none) has no territory and is
-- reported as unassigned.
with regions as (

    select distinct region from {{ ref('country_regions') }}
    union
    select 'Other' as region

),

segments (segment, segment_code, segment_order) as (

    values
        ('Enterprise', 'ENT', 1),
        ('Mid-Market', 'MM', 2),
        ('SMB', 'SMB', 3)

)

select
    regions.region || '-' || segments.segment_code as territory,
    regions.region,
    segments.segment,
    segments.segment_code,
    cast(segments.segment_order as integer) as segment_order
from regions
cross join segments
