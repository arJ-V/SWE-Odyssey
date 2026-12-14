-- Whom the operators reach at a tenant (ADR 0011), one contact per kind. The portal shows them to
-- the tenant; on-call calls the security contact when the tenant's audit export fails (ADR 0013).
CREATE TABLE tenant_contacts (
    tenant_id  text NOT NULL REFERENCES tenants (id),
    kind       text NOT NULL CHECK (kind IN ('billing', 'security', 'technical')),
    name       text NOT NULL DEFAULT '',
    email      text NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, kind)
);
