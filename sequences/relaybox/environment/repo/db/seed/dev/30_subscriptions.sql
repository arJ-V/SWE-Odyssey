-- The development tenant's subscriptions, one per development endpoint.
INSERT INTO subscriptions (id, tenant_id, endpoint_id, description, paused, version, created_at, updated_at) VALUES
    ('sub-dev-01', 't-dev', 'ep-dev-orders', 'all events', false, 1,
     (SELECT now FROM platform.sim_clock), (SELECT now FROM platform.sim_clock)),
    ('sub-dev-02', 't-dev', 'ep-dev-slow', 'all events', false, 1,
     (SELECT now FROM platform.sim_clock), (SELECT now FROM platform.sim_clock))
ON CONFLICT (id) DO NOTHING;
