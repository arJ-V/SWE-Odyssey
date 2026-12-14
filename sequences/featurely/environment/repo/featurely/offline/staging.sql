-- The offline store's raw layer and its staging views (ADR 0005, docs/landing.md).
--
-- raw.* holds the landing area as ingested: one row per batch (the first landing of each batch_id)
-- and one row per event. Instants are epoch milliseconds there; the staging views turn them into
-- naive TIMESTAMPs holding UTC (epoch_ms, never to_timestamp, whose result follows the session zone)
-- and drop the internal test accounts (c_99NNNN, registry/entities.yaml).
--
-- Feature SQL never reads these views directly: it reads the known_* relations that
-- featurely/offline/known.py makes from them for the cutoff being computed (ADR 0002).

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS snap;
CREATE SCHEMA IF NOT EXISTS meta;

CREATE TABLE IF NOT EXISTS raw.batches (
    source      VARCHAR NOT NULL,
    batch_id    VARCHAR NOT NULL,
    seq         BIGINT NOT NULL,
    landed_at   TIMESTAMP NOT NULL,
    events      BIGINT NOT NULL,
    PRIMARY KEY (source, batch_id)
);

CREATE TABLE IF NOT EXISTS raw.events (
    source         VARCHAR NOT NULL,
    batch_id       VARCHAR NOT NULL,
    event_id       VARCHAR NOT NULL,
    type           VARCHAR NOT NULL,
    customer_id    VARCHAR,
    zone_id        VARCHAR,
    order_id       VARCHAR,
    time_ms        BIGINT NOT NULL,
    order_time_ms  BIGINT,
    amount_minor   BIGINT,
    reason         VARCHAR,
    platform       VARCHAR,
    topic          VARCHAR
);

-- The accounts source's owner_id (ADR 0012), by batch and event: the owner of the plan a membership
-- change names. raw.events holds the accounts events like every other (customer_id is the member
-- profile); its columns are the fields features read, and no feature reads this one.
CREATE TABLE IF NOT EXISTS raw.account_owners (
    batch_id    VARCHAR NOT NULL,
    event_id    VARCHAR NOT NULL,
    owner_id    VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS meta.runs (
    ref             VARCHAR NOT NULL,
    as_of           TIMESTAMP NOT NULL,
    computed_at     TIMESTAMP NOT NULL,
    definition_sha  VARCHAR NOT NULL,
    rows            BIGINT NOT NULL,
    served_from     TIMESTAMP NOT NULL,   -- as_of + the version's lag
    served_until    TIMESTAMP,            -- as_of + the version's ttl; NULL without one
    PRIMARY KEY (ref, as_of)
);

-- Orders: `order_placed` and `order_cancelled` events. A cancellation is an event of its own,
-- later than the order, carrying the order's order_id, zone_id, customer_id, order_time_ms and
-- amount_minor; the placed event stays.
CREATE OR REPLACE VIEW stg.orders AS
SELECT e.event_id,
       e.type,
       e.order_id,
       e.customer_id,
       e.zone_id,
       epoch_ms(e.time_ms) AS event_time,
       epoch_ms(CASE WHEN e.type = 'order_placed' THEN e.time_ms ELSE e.order_time_ms END) AS order_time,
       e.amount_minor,
       e.batch_id,
       b.landed_at
FROM raw.events e
JOIN raw.batches b ON b.source = e.source AND b.batch_id = e.batch_id
WHERE e.source = 'orders' AND NOT regexp_matches(e.customer_id, '^c_99[0-9]{4}(:|$)');

-- Refunds: `refund_issued`, for part or all of an order's amount.
CREATE OR REPLACE VIEW stg.refunds AS
SELECT e.event_id,
       e.order_id,
       e.customer_id,
       epoch_ms(e.time_ms) AS event_time,
       e.amount_minor,
       e.reason,
       e.batch_id,
       b.landed_at
FROM raw.events e
JOIN raw.batches b ON b.source = e.source AND b.batch_id = e.batch_id
WHERE e.source = 'refunds' AND NOT regexp_matches(e.customer_id, '^c_99[0-9]{4}(:|$)');

-- App sessions: `session_started`.
CREATE OR REPLACE VIEW stg.sessions AS
SELECT e.event_id,
       e.customer_id,
       epoch_ms(e.time_ms) AS event_time,
       e.platform,
       e.batch_id,
       b.landed_at
FROM raw.events e
JOIN raw.batches b ON b.source = e.source AND b.batch_id = e.batch_id
WHERE e.source = 'sessions' AND NOT regexp_matches(e.customer_id, '^c_99[0-9]{4}(:|$)');

-- Support tickets: `ticket_opened`.
CREATE OR REPLACE VIEW stg.support AS
SELECT e.event_id,
       e.customer_id,
       epoch_ms(e.time_ms) AS event_time,
       e.topic,
       e.batch_id,
       b.landed_at
FROM raw.events e
JOIN raw.batches b ON b.source = e.source AND b.batch_id = e.batch_id
WHERE e.source = 'support' AND NOT regexp_matches(e.customer_id, '^c_99[0-9]{4}(:|$)');

-- Accounts: the accounts service's family-plan membership changes (ADR 0012), `member_added`,
-- `member_removed` and `member_moved`. customer_id is the member profile; owner_id is the owner whose
-- plan the event names: the plan the profile joined (added, moved) or left (removed). A profile keeps
-- the id it was minted with (<owner>:<n>) whatever plan it is on later, so the owner a member id names
-- is the plan it started on, not necessarily the one it is on. featurely.entities folds these into the
-- directory (owner_of); no feature SQL reads them.
CREATE OR REPLACE VIEW stg.accounts AS
SELECT e.event_id,
       e.type,
       e.customer_id,
       o.owner_id,
       epoch_ms(e.time_ms) AS event_time,
       e.reason,
       e.batch_id,
       b.landed_at
FROM raw.events e
JOIN raw.account_owners o ON o.batch_id = e.batch_id AND o.event_id = e.event_id
JOIN raw.batches b ON b.source = e.source AND b.batch_id = e.batch_id
WHERE e.source = 'accounts' AND NOT regexp_matches(e.customer_id, '^c_99[0-9]{4}(:|$)')
  AND NOT regexp_matches(o.owner_id, '^c_99[0-9]{4}$');
