-- Payment terms by sales segment (ADR 0011): the days after an invoice's issue that the customer has to
-- pay it. Terms are agreed in the contract, and the CRM's segment says which contract template an account
-- signed: self-serve customers pay on 14 days, mid-market on 30, enterprise on 45. An account the
-- crosswalk does not find, and any segment not listed, gets the template's default of 30.
select
    segment,
    cast(terms_days as integer) as terms_days,
    cast(is_default as boolean) as is_default
from (
    values
        ('SMB', 14, false),
        ('Mid-Market', 30, false),
        ('Enterprise', 45, false),
        ('Internal', 30, false),
        ('default', 30, true)
) as terms (segment, terms_days, is_default)
