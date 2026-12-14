-- streamyard probe stack: identities (passwords are set by the credentials hook at each reset).
ALTER ROLE postgres WITH PASSWORD NULL;
CREATE ROLE builder LOGIN;
CREATE ROLE reader LOGIN IN ROLE pg_read_all_data;
CREATE ROLE verifier LOGIN CREATEDB IN ROLE pg_read_all_data;
