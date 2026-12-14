-- The dead-letter index (sy-audit, ADR 0003): one row per letter on a registered dlq topic.
CREATE TABLE dead_letters (
    dlq_topic         text NOT NULL,
    dlq_partition     integer NOT NULL,
    dlq_offset        bigint NOT NULL,
    origin_topic      text,
    origin_partition  integer,
    origin_offset     bigint,
    reason            text,
    error             text,
    consumer          text,
    dead_at           timestamptz,
    indexed_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dlq_topic, dlq_partition, dlq_offset)
);
