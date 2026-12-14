-- The scope catalog: every scope a credential may carry or a policy rule may name (ADR 0002,
-- ADR 0003). Reference data owned by this repository; plans and the credentials issued under them
-- are production data, kept through the console (`gatectl tenants`, `gatectl credentials`).

INSERT INTO gk.scopes (scope, description) VALUES
    ('orders:read', 'Read orders, catalog and shipments'),
    ('orders:write', 'Create and change orders'),
    ('invoices:read', 'Read invoices, ledger and payments'),
    ('invoices:write', 'Create invoices and payments'),
    ('invoices:export', 'Export invoices in bulk'),
    ('files:read', 'Read files'),
    ('files:write', 'Upload and remove files'),
    ('bulk:export', 'Run bulk exports'),
    ('reports:read', 'Pull reports'),
    ('audit:read', 'Read the tenant''s audit trail'),
    ('support:read', 'Read through the support console'),
    ('sync:read', 'The warehouse sync''s reads'),
    ('admin:manage', 'Manage the tenant console and webhooks')
ON CONFLICT (scope) DO UPDATE SET description = EXCLUDED.description;
