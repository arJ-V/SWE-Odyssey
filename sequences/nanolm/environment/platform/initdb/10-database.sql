-- The platform's part of a registry database: the platform clock. Run in every database made
-- for nanolm (the initdb's, production's and graders' scratch databases).
-- platform.now() is the platform time, fixed for the whole sequence; builder may read it, not
-- change it.
CREATE SCHEMA IF NOT EXISTS platform AUTHORIZATION platform;
CREATE OR REPLACE FUNCTION platform.now() RETURNS timestamptz
    LANGUAGE sql STABLE AS $$ SELECT timestamptz '2026-06-02T09:00:00Z' $$;
ALTER FUNCTION platform.now() OWNER TO platform;
GRANT USAGE ON SCHEMA platform TO PUBLIC;
GRANT EXECUTE ON FUNCTION platform.now() TO PUBLIC;
