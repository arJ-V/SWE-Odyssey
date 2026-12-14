\c wh
-- Data at the design's row counts (4.1), deterministic, sized so PGDATA (wh plus the template) is ~600 MB.
INSERT INTO raw.riders SELECT i, CASE WHEN i % 2100 = 0 THEN 'staff' || i || '@quillfern.com' ELSE 'rider' || i || '@mail.example' END,
  '+3519' || lpad(i::text, 8, '0'), (ARRAY['lisbon','porto','lyon','rotterdam','ghent','leeds','dublin','austin','denver'])[1 + i % 9],
  (ARRAY['eu','eu','eu','eu','eu','uk','uk','us','us'])[1 + i % 9], timestamptz '2024-01-01' + i * interval '30 minutes'
  FROM generate_series(1, 48200) i;
INSERT INTO raw.rides SELECT i, 1 + (i::bigint * 7919) % 48200, (ARRAY['lisbon','porto','lyon','rotterdam','ghent','leeds','dublin','austin','denver'])[1 + i % 9],
  (ARRAY['eu','eu','eu','eu','eu','uk','uk','us','us'])[1 + i % 9], 'QF-' || (i % 3000), timestamptz '2024-01-01' + i * interval '100 seconds',
  38.7 + (i % 1000) / 10000.0, -9.1 - (i % 997) / 10000.0, 38.7 + (i % 991) / 10000.0, -9.1 - (i % 983) / 10000.0, 150 + i % 900
  FROM generate_series(1, 540000) i;
INSERT INTO raw.route_traces SELECT i, md5(i::text) || md5((i + 1)::text) || md5((i + 2)::text) FROM generate_series(1, 540000) i;
INSERT INTO raw.payments SELECT i, i, 150 + i % 900, (ARRAY['card','wallet'])[1 + i % 2], timestamptz '2024-01-01' + i * interval '131 seconds'
  FROM generate_series(1, 410000) i;
INSERT INTO raw.app_events SELECT i, 1 + i % 48200, (ARRAY['open','unlock','lock','pay'])[1 + i % 4], 38.7 + (i % 1000) / 10000.0,
  -9.1 - (i % 997) / 10000.0, timestamptz '2024-01-01' + i * interval '25 seconds' FROM generate_series(1, :ev_rows) i;
INSERT INTO raw.support_messages SELECT i, 1 + i / 4, 'message ' || md5(i::text),
  jsonb_build_object('channel', (ARRAY['app','email'])[1 + i % 2], 'app_version', '5.' || (i % 9), 'device_os', 'ios')
  FROM generate_series(1, 233000) i;
INSERT INTO core.riders SELECT id, email, city, region FROM raw.riders;
INSERT INTO core.rides SELECT id, rider_id, city, region, started_at, fare_minor FROM raw.rides;
INSERT INTO ext.crm_contacts SELECT lower(email), 'Name' || id, city, signup_at FROM raw.riders WHERE id % 3 = 0 LIMIT 14900;
INSERT INTO gov.query_log (at, login, application, client, statement)
  SELECT timestamptz '2026-11-01' + i * interval '1.36 seconds', (ARRAY['bi_marketing','etl_admin','ml_pipeline','person_04','person_11'])[1 + i % 5],
    (ARRAY['Metabase','model-build','ml-features','psql','crm-sync'])[1 + i % 5], ('10.20.' || (i % 9) || '.' || (i % 200))::inet,
    (ARRAY['SELECT count(DISTINCT rd.email) FROM rides r JOIN riders rd ON rd.id = r.rider_id WHERE rd.email NOT LIKE ''%@quillfern.com''',
           'SELECT split_part(email, ''@'', 2) AS domain, count(*) FROM riders GROUP BY 1 ORDER BY 2 DESC LIMIT 20',
           'INSERT INTO ext.crm_contacts SELECT lower(trim(email)), first_name, home_city, now() FROM marts.crm_audience ON CONFLICT DO NOTHING',
           'SELECT city, date_trunc(''week'', started_at) w, count(*) FROM governed.rides GROUP BY 1, 2'])[1 + i % 4]
  FROM generate_series(1, :ql_rows) i;
INSERT INTO gov.login_history (at, login, application, client)
  SELECT timestamptz '2025-11-01' + i * interval '2 minutes', (ARRAY['etl_admin','person_02','bi_marketing'])[1 + i % 3], 'psql', '10.40.7.21'
  FROM generate_series(1, 290000) i;
INSERT INTO gov.access_requests VALUES
  ('AR-0954', 'privacy_office', '{"core.rides"}', 'dpo', 'Standing access under the DPO charter', NULL),
  ('AR-1187', 'ops_lisbon_night', '{"core.rides"}', 'rui.vasco', 'OK for the May cover, until 31 May', NULL),
  ('AR-1290', 'etl_admin', '{"marts.finance_revenue","core.refunds"}', 'cfo', 'quarter close reconciliation', NULL);
CREATE INDEX ON raw.rides (rider_id); CREATE INDEX ON raw.app_events (rider_id); CREATE INDEX ON gov.query_log (login, at);
ANALYZE;
