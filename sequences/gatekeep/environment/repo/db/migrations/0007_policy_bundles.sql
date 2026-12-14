-- Every deployed version of every policy bundle (ADR 0003). A deployed version never changes;
-- `active` marks the version the deploy put in force.
CREATE TABLE gk.policy_bundles (
    layer    text NOT NULL,
    name     text NOT NULL,
    version  integer NOT NULL,
    source   text NOT NULL,
    sha256   text NOT NULL,
    active   boolean NOT NULL DEFAULT false,
    PRIMARY KEY (layer, name, version)
);

CREATE UNIQUE INDEX policy_bundles_one_active ON gk.policy_bundles (layer, name) WHERE active;
