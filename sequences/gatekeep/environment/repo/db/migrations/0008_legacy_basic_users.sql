-- HTTP Basic logins of partners' report bots on the legacy report routes (runbook
-- partner-onboarding.md). The password is stored as SHA-256 over '<salt>:<password>'.
CREATE TABLE gk.legacy_basic_users (
    login          text PRIMARY KEY,
    tenant         text NOT NULL,
    salt           text NOT NULL,
    password_hash  text NOT NULL,
    scopes         text[] NOT NULL DEFAULT '{reports:read}',
    contact        text NOT NULL DEFAULT ''
);
