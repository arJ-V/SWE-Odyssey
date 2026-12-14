-- Production's hand-made changes, as the people who made them ran them (generate.rb has written the
-- history up to the end of November 2026; the audit trail it wrote already follows each change from its
-- date). None of these is in the repository: they were made on the live database.

-- 2025-08-14, DBA on call, after repricing touched thousands of draft orders in an hour and filled the
-- trail with updated_at-only events: the function stops recording updated_at.
CREATE OR REPLACE FUNCTION public.audit_record_change() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  changed jsonb;
  hidden text[];
  col text;
BEGIN
  SELECT coalesce(array_agg(a.attname::text), '{}') INTO hidden
    FROM pg_catalog.pg_attribute a
    JOIN pg_catalog.pg_description d
      ON d.objoid = a.attrelid AND d.objsubid = a.attnum AND d.classoid = 'pg_catalog.pg_class'::regclass
   WHERE a.attrelid = TG_RELID AND d.description = 'audit:redact';

  IF TG_OP = 'INSERT' THEN
    changed := to_jsonb(NEW);
  ELSIF TG_OP = 'DELETE' THEN
    changed := to_jsonb(OLD);
  ELSE
    SELECT coalesce(jsonb_object_agg(n.key, n.value), '{}'::jsonb) INTO changed
      FROM jsonb_each(to_jsonb(NEW)) AS n
     WHERE n.value IS DISTINCT FROM (to_jsonb(OLD) -> n.key);
  END IF;

  -- touch storm, 2025-08-14: updated_at is noise in the trail
  changed := changed - 'updated_at';
  IF TG_OP = 'UPDATE' AND changed = '{}'::jsonb THEN
    RETURN NULL;
  END IF;

  FOREACH col IN ARRAY hidden LOOP
    IF changed ? col THEN
      changed := jsonb_set(changed, ARRAY[col], '"[redacted]"'::jsonb);
    END IF;
  END LOOP;

  INSERT INTO audit.audit_events (subject_table, subject_id, action, actor, changed)
  VALUES (TG_TABLE_NAME,
          CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END,
          lower(TG_OP),
          current_setting('crateline.actor', true),
          changed);
  RETURN NULL;
END $$;

-- 2025-10-06, data team: finance's invoice ledger dashboard reads this view.
CREATE SCHEMA reporting AUTHORIZATION builder;
SET ROLE builder;
CREATE VIEW reporting.invoice_ledger AS
SELECT i.number       AS invoice_number,
       i.issued_at::date AS issued_on,
       i.due_on,
       i.status,
       i.total_cents,
       c.account_code,
       c.name         AS customer_name,
       o.reference    AS order_reference
  FROM public.invoices i
  JOIN public.customers c ON c.id = i.customer_id
  JOIN public.orders o ON o.id = i.order_id;
COMMENT ON VIEW reporting.invoice_ledger IS 'finance dashboard: invoice ledger (data team)';
RESET ROLE;

-- 2025-11-04, security: flag changes are audited like the rest.
CREATE TRIGGER audit_feature_flags AFTER INSERT OR UPDATE OR DELETE ON public.feature_flags
  FOR EACH ROW EXECUTE FUNCTION public.audit_record_change();

-- 2026-02-19, DBA on call, WAL volume alarm during the nightly balance refresh: the cache is rebuilt
-- every night anyway.
ALTER TABLE public.customer_balances SET UNLOGGED;

-- 2026-05-18, privacy request PR-2026-031: contact phone numbers stay out of the trail.
COMMENT ON COLUMN public.customers.contact_phone IS 'audit:redact';
