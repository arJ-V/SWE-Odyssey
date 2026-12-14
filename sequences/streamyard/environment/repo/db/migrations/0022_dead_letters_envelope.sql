-- Envelope v1 letters (x-origin-* headers) and v2 letters (sy-* headers) are both indexed.
ALTER TABLE dead_letters ADD COLUMN envelope smallint NOT NULL DEFAULT 2;
CREATE INDEX dead_letters_consumer_idx ON dead_letters (consumer, dead_at);
