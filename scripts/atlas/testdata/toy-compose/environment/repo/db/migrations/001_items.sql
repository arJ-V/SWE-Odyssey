-- The catalogue. Stock levels are not kept here: they come from the warehouse feed
-- (warehouse.stock_moves), which this service reads but never writes.
CREATE TABLE items (
    sku  text PRIMARY KEY,
    name text NOT NULL
);
