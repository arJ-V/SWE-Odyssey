-- The gateway's configuration as `gatectl deploy --component config` stores it: the registries
-- under gateway/ and errors/, as JSON documents.
CREATE TABLE gk.routes (
    ord  integer NOT NULL,
    id   text PRIMARY KEY,
    doc  jsonb NOT NULL
);

CREATE TABLE gk.upstreams (
    name text PRIMARY KEY,
    doc  jsonb NOT NULL
);

-- routes (file-level settings), headers, metrics, taxonomy
CREATE TABLE gk.settings (
    name text PRIMARY KEY,
    doc  jsonb NOT NULL
);
