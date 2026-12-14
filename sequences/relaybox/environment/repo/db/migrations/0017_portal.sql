-- relay:no-transaction
-- The customer portal (ADR 0019): the test requests tenants send to their endpoints from the
-- portal ("Send test event"). They are not deliveries: no event, no dispatch_log entry, not billed;
-- this table is the portal's own record of them, shown on the endpoint's page.
CREATE TABLE portal_test_sends (
    id          bigserial PRIMARY KEY,
    tenant_id   text NOT NULL REFERENCES tenants (id),
    endpoint_id text NOT NULL REFERENCES endpoints (id),
    event_type  text NOT NULL,
    outcome     text NOT NULL,
    status_code integer,
    duration_ms integer NOT NULL,
    error       text NOT NULL DEFAULT '',
    key_id      text NOT NULL,
    sent_at     timestamptz NOT NULL
);
CREATE INDEX portal_test_sends_endpoint ON portal_test_sends (endpoint_id, id DESC);

-- The message log lists a tenant's events newest first.
CREATE INDEX CONCURRENTLY events_tenant_ingested ON events (tenant_id, ingested_at DESC, id DESC);
