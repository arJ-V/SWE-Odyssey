-- Reference data, upserted by `streamctl deploy --component seed` (idempotent).
INSERT INTO currencies (code, minor_units, name) VALUES
    ('GBP', 2, 'Pound sterling'),
    ('EUR', 2, 'Euro')
ON CONFLICT (code) DO UPDATE SET minor_units = EXCLUDED.minor_units, name = EXCLUDED.name;

INSERT INTO reason_codes (code, description, refundable) VALUES
    ('DAMAGED',        'Item arrived damaged', true),
    ('NOT_AS_DESCRIBED', 'Item not as described', true),
    ('LATE',           'Delivered after the promised date', true),
    ('MISSING_ITEM',   'Item missing from the order', true),
    ('CHANGED_MIND',   'Customer changed their mind (returns window)', true),
    ('PRICE_MATCH',    'Price match against a competitor', true),
    ('GOODWILL',       'Goodwill gesture by customer service', true),
    ('DUPLICATE_CHARGE', 'Customer charged twice by the payment provider', true),
    ('SUBSTITUTION',   'Substituted item rejected at the door', true),
    ('OTHER',          'Other (see note)', true)
ON CONFLICT (code) DO UPDATE SET description = EXCLUDED.description, refundable = EXCLUDED.refundable;
