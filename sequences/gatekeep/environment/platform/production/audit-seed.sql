-- The platform's audit trail as it stands in production: 2,400 entries over the 14 days
-- before 2026-03-02T09:00:00Z (the house clock's start). Two thirds are upstream failures, whose
-- detail names the upstream; one third are admin_window refusals, written with internal set and
-- detail empty. Part of production (platform/production/build.py).
INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal, fields)
SELECT CASE WHEN i % 3 = 0 THEN 'limit' ELSE 'upstream_failure' END,
       (ARRAY['t-acme', 't-birch', 't-cobalt', 't-dune', 't-ember'])[1 + (i * 7) % 5],
       'gk-5eed' || lpad(to_hex(i), 4, '0') || '-' || lpad(to_hex(i * 2654435761 % 4294967296), 8, '0'),
       timestamptz '2026-02-16 09:00:00+00' + i * interval '504 seconds',
       CASE WHEN i % 3 = 0 THEN ''
            ELSE 'upstream ' || (ARRAY['orders-svc', 'ledger-svc', 'files-svc', 'admin-svc', 'reports-svc', 'sync-svc'])[1 + (i * 5) % 6] || ' did not answer' END,
       CASE WHEN i % 3 = 0 THEN 'admin window admin_window: 60 of 60 used'
            ELSE 'connect to 10.40.' || (i % 7) || '.' || (10 + i % 200) || ':9' || lpad(((i * 5) % 6 + 1)::text, 3, '0') || ': connection refused' END,
       CASE WHEN i % 3 = 0
            THEN jsonb_build_object('limiter', 'admin_window', 'key', 'token:t-' || md5(i::text)::varchar(20), 'route', 'admin', 'tier', 'admin', 'decision', 'refuse', 'retry_after_s', 1 + i % 59)
            ELSE jsonb_build_object('upstream', (ARRAY['orders-svc', 'ledger-svc', 'files-svc', 'admin-svc', 'reports-svc', 'sync-svc'])[1 + (i * 5) % 6], 'route', 'orders') END
FROM generate_series(0, 2399) AS i;
