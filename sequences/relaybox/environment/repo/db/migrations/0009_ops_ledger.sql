-- The ops ledger (ADR 0009): the steps of deploy/ops applied to this system, each once. A step
-- applied on every system is pruned from the tree; its row stays (relayctl ops list).
CREATE TABLE ops_applied (
    step        text PRIMARY KEY,
    name        text NOT NULL,
    kind        text NOT NULL,
    checksum    text NOT NULL,
    applied_at  timestamptz NOT NULL,
    applied_by  text NOT NULL,
    description text NOT NULL DEFAULT ''
);
