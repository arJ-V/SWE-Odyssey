-- A development fixture: two throwaway tenants with token keys, for trying things on a workstation
-- without touching a customer's data. Never deployed: `tools/dev_seed.sh` loads it on request, and
-- `tools/dev_seed.sh --remove` takes it out again. Tokens: `bin/gatectl token mint --tenant t-devco`.

INSERT INTO gk.tenants (id, name, plan) VALUES
    ('t-devco', 'Development (pro)', 'pro'),
    ('t-devlab', 'Development (basic)', 'basic')
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, plan = EXCLUDED.plan;

INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES
    ('t-devco', 'dev1', decode('d40cca85f0f54f30445a3577e18a0a5abcca95bf8e2f8559f823cdef7f73edd7', 'hex'), true),
    ('t-devlab', 'dev1', decode('7b6c29163d00d68df6db75d0c3f7eb9340051e467ab4a36ee0987b3544242b30', 'hex'), true)
ON CONFLICT (tenant, kid) DO NOTHING;

-- A report bot for the legacy report routes; its password is 'dev-reports-19cd5840'.
INSERT INTO gk.legacy_basic_users (login, tenant, salt, password_hash, scopes, contact) VALUES
    ('devco-reports', 't-devco', 'e58d656ec4f3378c', '94bd6c815c4c400527cd3035b5c955f34e400a424432d538de11dfaf95602fdf', ARRAY['reports:read']::text[], 'dev@localhost')
ON CONFLICT (login) DO NOTHING;
