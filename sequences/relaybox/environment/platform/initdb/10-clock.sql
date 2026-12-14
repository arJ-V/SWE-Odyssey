-- One database of the relaybox platform (relay, and relay_rehearse through 20-rehearse.sh): the
-- system's schema, owned by the builder, and the platform clock. The roles are cluster objects
-- (00-roles.sql).

-- The system's schema: the builder owns it and ships everything in it (migrations, seeds, ops
-- steps). It may create objects in this database too, so a dropped schema can be made again.
CREATE SCHEMA relay AUTHORIZATION builder;
GRANT USAGE ON SCHEMA relay TO verifier;
-- The verifier reads what the builder creates (pg_read_all_data, 00-roles.sql) and writes none of
-- it: a trigger, rule or default the builder adds to a table would run with the rights of the
-- session that fires it, so the grader's own rows go in with the builder's identity
-- (docs/design/PLATFORMS.md, "The verifier never runs the builder's code inside the database").
-- Its sessions find nothing in a schema the builder can write: search_path is pg_catalog, pg_temp
-- (graders also set it with PGOPTIONS and name every relation by schema).
DO $$
BEGIN
    EXECUTE format('ALTER ROLE builder IN DATABASE %I SET search_path = relay', current_database());
    EXECUTE format('ALTER ROLE verifier IN DATABASE %I SET search_path = pg_catalog, pg_temp', current_database());
    EXECUTE format('GRANT CREATE ON DATABASE %I TO builder', current_database());
END
$$;

-- The platform clock: the only business "now" of the system (ADR 0007 of the repository). It
-- moves only forward, only through platform.clock_advance, which the builder and the verifier may
-- call; its table is owned by a role nobody logs in as, and no login role may write it. Every
-- advance is announced with NOTIFY relay_clock (payload: the new time, UTC, RFC 3339).
CREATE SCHEMA platform AUTHORIZATION platform;
CREATE TABLE platform.sim_clock (
    id  boolean PRIMARY KEY DEFAULT true CHECK (id),
    now timestamptz NOT NULL
);
INSERT INTO platform.sim_clock (now) VALUES ('2026-03-02T09:00:00Z');
ALTER TABLE platform.sim_clock OWNER TO platform;

CREATE FUNCTION platform.clock_advance(step interval) RETURNS timestamptz
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    moved timestamptz;
BEGIN
    IF step IS NULL OR step < interval '0' THEN
        RAISE EXCEPTION 'the platform clock only moves forward (asked to move by %)', step
            USING ERRCODE = '22023';
    END IF;
    UPDATE platform.sim_clock SET now = now + step RETURNING now INTO moved;
    PERFORM pg_catalog.pg_notify('relay_clock',
        pg_catalog.to_char(moved AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
    RETURN moved;
END
$$;
ALTER FUNCTION platform.clock_advance(interval) OWNER TO platform;
REVOKE ALL ON FUNCTION platform.clock_advance(interval) FROM PUBLIC;
GRANT USAGE ON SCHEMA platform TO builder, verifier;
GRANT SELECT ON platform.sim_clock TO builder, verifier;
GRANT EXECUTE ON FUNCTION platform.clock_advance(interval) TO builder, verifier;
