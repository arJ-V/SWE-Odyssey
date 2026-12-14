-- Reference data the code owns: the retry tiers (ADR 0006) and the dispatch control row. Loaded by
-- `relayctl deploy --component seed` on every system; idempotent upserts. Tenants, keys, endpoints
-- and subscriptions are customer data: they live on each system, not here (development data:
-- db/seed/dev/, `relayctl dev seed`).

-- ADR 0006: delay before attempt n+1 = min(cap, base * factor^(n-1)), jittered; 15 attempts.
INSERT INTO retry_tiers (name, base_seconds, factor, cap_seconds, max_attempts) VALUES
    ('standard', 10, 2, 3600, 15),
    ('patient', 1800, 16, 86400, 15)
ON CONFLICT (name) DO UPDATE SET base_seconds = EXCLUDED.base_seconds, factor = EXCLUDED.factor,
    cap_seconds = EXCLUDED.cap_seconds, max_attempts = EXCLUDED.max_attempts;

INSERT INTO dispatch_control (id, paused, reason) VALUES (true, false, '') ON CONFLICT (id) DO NOTHING;
