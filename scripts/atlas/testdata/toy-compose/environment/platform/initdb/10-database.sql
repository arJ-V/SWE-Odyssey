-- One database of the toy-compose platform: the builder's grants, the protected warehouse feed and
-- its seed. initdb runs it for the main database (shelf); it is [platform].database_init, so the
-- graders' scratch databases get it too (compose_grader.scratch_database). The roles are cluster
-- objects (00-roles.sql).

GRANT CREATE, USAGE ON SCHEMA public TO builder;

-- Protected data: the warehouse system's stock movements. Owned by a role nobody logs in as, in a
-- schema of its own (so the builder cannot drop it with the public schema); the builder may only
-- read it. Grader-made movements (verifier) are the only writes during a trial.
CREATE SCHEMA warehouse AUTHORIZATION warehouse;
CREATE TABLE warehouse.stock_moves (
    id       bigserial PRIMARY KEY,
    sku      text NOT NULL,
    delta    integer NOT NULL,
    moved_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE warehouse.stock_moves OWNER TO warehouse;
ALTER SEQUENCE warehouse.stock_moves_id_seq OWNER TO warehouse;
GRANT USAGE ON SCHEMA warehouse TO builder;
GRANT SELECT ON warehouse.stock_moves TO builder;

-- The feed's seed: one opening movement for each of the 50 sample items (sku-001 .. sku-050).
INSERT INTO warehouse.stock_moves (sku, delta)
SELECT 'sku-' || lpad(i::text, 3, '0'), 5 + i % 11 FROM generate_series(1, 50) AS i;
