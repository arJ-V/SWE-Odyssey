-- API keys (development secrets; production keys are issued by operators). The secret is stored as
-- its hex sha256. key-ops has every scope (relayctl uses it, RELAY_OPS_KEY); each tenant has one
-- key; key-billing is billing-sim's (RELAY_BILLING_KEY).
INSERT INTO api_keys (id, tenant_id, name, secret_hash, scopes, created_at) VALUES
    ('key-ops', NULL, 'relayctl and operators', encode(sha256(convert_to('rk_dev_ops_2a43915d3b82a9788d534541', 'UTF8')), 'hex'),
     '{subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,endpoints:admin,events:write,tenants:admin,deliveries:read,deliveries:replay,dispatch:admin,audit:read,bridge:ingest}', '2025-03-01T00:00:00Z'),
    ('key-billing', 't-billing', 'billing-sim', encode(sha256(convert_to('rk_dev_billing_b9e860bde0dfbeabebae8f2d', 'UTF8')), 'hex'),
     '{bridge:ingest}', '2025-03-01T00:00:00Z'),
    ('key-aurora', 't-aurora', 'aurora production key', encode(sha256(convert_to('rk_dev_aurora_8b4ab11ad48d2524a6a8c186', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z'),
    ('key-birch', 't-birch', 'birch production key', encode(sha256(convert_to('rk_dev_birch_c7a56e8d3cad1431ceb6338d', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z'),
    ('key-cobalt', 't-cobalt', 'cobalt production key', encode(sha256(convert_to('rk_dev_cobalt_7e1089ba2433bd566166b1c2', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z'),
    ('key-delta', 't-delta', 'delta production key', encode(sha256(convert_to('rk_dev_delta_3482431dd288a2be0a279c6f', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z'),
    ('key-ember', 't-ember', 'ember production key', encode(sha256(convert_to('rk_dev_ember_fd1242ab036681c7b60f70a5', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z'),
    ('key-fjord', 't-fjord', 'fjord production key', encode(sha256(convert_to('rk_dev_fjord_4e1dd7ec8a8116782793639e', 'UTF8')), 'hex'),
     '{events:write,subscriptions:read,subscriptions:write,endpoints:read,endpoints:write,deliveries:read,deliveries:replay,audit:read}', '2025-12-01T00:00:00Z')
ON CONFLICT (id) DO UPDATE SET tenant_id = EXCLUDED.tenant_id, name = EXCLUDED.name,
    secret_hash = EXCLUDED.secret_hash, scopes = EXCLUDED.scopes;
