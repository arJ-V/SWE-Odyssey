-- Tenant settings kept through the console (ADR 0011, `gatectl settings`): free-form keys that
-- account management, billing and support record for a tenant. Keys are dotted words
-- (`billing.invoice_day`); values are text.
CREATE TABLE gk.tenant_settings (
    tenant      text NOT NULL,
    key         text NOT NULL,
    value       text NOT NULL,
    updated_at  bigint NOT NULL,
    updated_by  text NOT NULL DEFAULT '',
    PRIMARY KEY (tenant, key)
);
