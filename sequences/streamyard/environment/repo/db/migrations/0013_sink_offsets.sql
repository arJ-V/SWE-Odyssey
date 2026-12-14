-- Offsets of transactional sinks (consume.TxSink, ADR 0002): the next offset to read per
-- group and partition, written in the same transaction as the sink's rows.
CREATE TABLE sink_offsets (
    group_id    text NOT NULL,
    topic       text NOT NULL,
    partition   integer NOT NULL,
    next_offset bigint NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, topic, partition)
);
