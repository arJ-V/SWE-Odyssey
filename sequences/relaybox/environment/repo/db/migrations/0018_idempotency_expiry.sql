-- relay:no-transaction
-- Expired idempotency rows are removed by relay-jobs' housekeeping (internal/housekeeping), oldest
-- first; this index finds them without reading the table.
CREATE INDEX CONCURRENTLY idempotency_keys_expires ON idempotency_keys (expires_at);
