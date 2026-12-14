-- A development tenant to try things with (`relayctl dev seed`; never loaded by deploy). It is
-- not a customer: its ids are dev-*, and it has no history.
INSERT INTO tenants (id, name, plan, created_at) VALUES
    ('t-dev', 'Development tenant', 'pro', (SELECT now FROM platform.sim_clock))
ON CONFLICT (id) DO NOTHING;
INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) VALUES
    ('t-dev', 2, 500, (SELECT now FROM platform.sim_clock))
ON CONFLICT (tenant_id) DO NOTHING;
