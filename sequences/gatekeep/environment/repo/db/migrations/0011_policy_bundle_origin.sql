-- Where each bundle version came from (ADR 0011): `deploy` (the repository's files, `gatectl
-- deploy`) or `push` (the console's emergency path, `gatectl policy push`), when it was last
-- activated (Unix seconds, business time) and by whom.
ALTER TABLE gk.policy_bundles
    ADD COLUMN origin text NOT NULL DEFAULT 'deploy' CHECK (origin IN ('deploy', 'push')),
    ADD COLUMN activated_at bigint,
    ADD COLUMN activated_by text NOT NULL DEFAULT '';
