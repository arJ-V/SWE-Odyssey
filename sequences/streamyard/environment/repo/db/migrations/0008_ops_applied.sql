-- The ops ledger (ADR 0005): every live change applied to this environment, in order.
CREATE TABLE ops_applied (
    number       integer PRIMARY KEY,
    name         text NOT NULL UNIQUE,
    kind         text NOT NULL,
    phase        text NOT NULL DEFAULT 'post' CHECK (phase IN ('pre', 'post')),
    description  text NOT NULL DEFAULT '',
    checksum     text NOT NULL,
    applied_at   timestamptz NOT NULL DEFAULT now(),
    applied_by   text NOT NULL DEFAULT current_user
);

-- Services paused by a ledger step (service.pause / service.resume): `streamctl up` does not
-- start a paused service, and `streamctl status` shows the step that paused it.
CREATE TABLE service_state (
    service     text PRIMARY KEY,
    paused      boolean NOT NULL DEFAULT false,
    changed_by  text NOT NULL,
    changed_at  timestamptz NOT NULL DEFAULT now()
);
