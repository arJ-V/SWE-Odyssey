-- Tenants, their dispatch quotas, the retry tiers and the dispatch switch. Idempotent upserts.
-- Weights follow the plan (ADR 0002): basic 1, pro 2, enterprise 3; internal tenants 1.
INSERT INTO tenants (id, name, plan, created_at) VALUES
    ('t-aurora',  'Aurora Mobility Labs',       'enterprise', '2025-04-14T10:00:00Z'),
    ('t-birch',   'Birchwood Outfitters',       'pro',        '2025-05-02T08:30:00Z'),
    ('t-cobalt',  'Cobalt Harbor Logistics',    'pro',        '2025-06-19T13:15:00Z'),
    ('t-delta',   'Delta Orchard Market',       'basic',      '2025-09-08T09:45:00Z'),
    ('t-ember',   'Ember Ledger Accounting',    'basic',      '2025-10-21T11:20:00Z'),
    ('t-fjord',   'Fjordline Creative',         'pro',        '2025-11-30T16:05:00Z'),
    ('t-billing', 'relaybox billing (internal)', 'internal',  '2025-03-01T00:00:00Z')
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, plan = EXCLUDED.plan;

INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) VALUES
    ('t-aurora',  3, 500, '2025-04-14T10:00:00Z'),
    ('t-birch',   2, 500, '2025-05-02T08:30:00Z'),
    ('t-cobalt',  2, 500, '2025-06-19T13:15:00Z'),
    ('t-ember',   1, 500, '2025-10-21T11:20:00Z'),
    ('t-billing', 1, 500, '2025-03-01T00:00:00Z')
ON CONFLICT (tenant_id) DO UPDATE SET weight = EXCLUDED.weight, max_in_flight = EXCLUDED.max_in_flight;

-- ADR 0006: delay before attempt n+1 = min(cap, base * factor^(n-1)), jittered; 15 attempts.
INSERT INTO retry_tiers (name, base_seconds, factor, cap_seconds, max_attempts) VALUES
    ('standard', 10, 2, 3600, 15),
    ('patient', 1800, 16, 86400, 15)
ON CONFLICT (name) DO UPDATE SET base_seconds = EXCLUDED.base_seconds, factor = EXCLUDED.factor,
    cap_seconds = EXCLUDED.cap_seconds, max_attempts = EXCLUDED.max_attempts;

INSERT INTO dispatch_control (id, paused, reason) VALUES (true, false, '') ON CONFLICT (id) DO NOTHING;
