-- Fulfilment channels the warehouse dashboard knows. orders.fulfilment refers to them.
CREATE TABLE fulfilment_channels (
    code        text PRIMARY KEY,
    description text NOT NULL,
    active      boolean NOT NULL DEFAULT true
);
