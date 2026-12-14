-- Replays (streamctl replay, ADR 0009): who moved a group back, from where.
CREATE TABLE replay_audit (
    id            bigserial PRIMARY KEY,
    requested_at  timestamptz NOT NULL DEFAULT now(),
    requested_by  text NOT NULL DEFAULT current_user,
    group_id      text NOT NULL,
    topic         text NOT NULL,
    from_spec     text NOT NULL,
    start_offsets jsonb NOT NULL,
    note          text NOT NULL DEFAULT ''
);
