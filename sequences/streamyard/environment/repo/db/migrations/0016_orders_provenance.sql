-- Where a row came from: the path that landed it (avro: the orders contract; kiosk-json) and its
-- position on the topic.
ALTER TABLE orders
    ADD COLUMN source        text NOT NULL DEFAULT 'avro',
    ADD COLUMN src_partition integer,
    ADD COLUMN src_offset    bigint,
    ADD COLUMN schema_id     integer;
