-- Delivery states and the transitions between them (ADR 0002). Every change of deliveries.state
-- must be a pair listed in delivery_transitions (a NULL from_state: a state a delivery may start
-- in); the trigger deliveries_state_guard (0005) refuses any other with SQLSTATE RB001.
CREATE TYPE delivery_state AS ENUM ('pending', 'scheduled', 'in_flight', 'succeeded', 'dead', 'held');

CREATE TABLE delivery_transitions (
    from_state delivery_state,
    to_state   delivery_state NOT NULL,
    UNIQUE NULLS NOT DISTINCT (from_state, to_state)
);

INSERT INTO delivery_transitions (from_state, to_state) VALUES
    (NULL, 'pending'),           -- fan-out
    ('pending', 'in_flight'),    -- dispatched
    ('pending', 'held'),         -- its endpoint's breaker is not closed
    ('in_flight', 'succeeded'),
    ('in_flight', 'scheduled'),  -- failed; the next attempt is scheduled
    ('in_flight', 'dead'),       -- refused, or the tier's last attempt
    ('in_flight', 'held'),       -- a probe whose breaker opened again
    ('in_flight', 'pending'),    -- its lease expired
    ('scheduled', 'in_flight'),  -- a due retry, sent
    ('scheduled', 'held'),       -- a due retry whose breaker is not closed
    ('held', 'in_flight'),       -- a probe, or released when the breaker closed
    ('dead', 'pending');         -- requeued by an operator

CREATE FUNCTION deliveries_state_guard() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    previous delivery_state;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.state = OLD.state THEN
            RETURN NEW;
        END IF;
        previous := OLD.state;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM delivery_transitions t
                   WHERE t.from_state IS NOT DISTINCT FROM previous AND t.to_state = NEW.state) THEN
        RAISE EXCEPTION 'illegal delivery transition %->%', COALESCE(previous::text, 'NULL'), NEW.state
            USING ERRCODE = 'RB001';
    END IF;
    RETURN NEW;
END
$$;
