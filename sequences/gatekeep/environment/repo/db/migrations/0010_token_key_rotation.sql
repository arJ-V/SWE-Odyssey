-- Key rotation (ADR 0002, "Keys"): a tenant's active key signs new root tokens; a key rotated out
-- keeps verifying the tokens it signed until it is retired.
ALTER TABLE gk.token_keys ADD COLUMN retired boolean NOT NULL DEFAULT false;
ALTER TABLE gk.token_keys ADD CONSTRAINT token_keys_active_not_retired CHECK (NOT (active AND retired));
