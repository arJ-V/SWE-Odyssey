-- The business date (conventions C4): the latest day Tallybird delivered invoices.
select max(last_drop_dt) as business_date
from {{ ref('stg_tallybird__invoices') }}
