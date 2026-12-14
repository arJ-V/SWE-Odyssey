# The audit trail (ADR 0005): every change to customers, orders and invoices is recorded by a trigger
# in audit.audit_events, with the actor the app sets on its session (crateline.actor).
class CreateAuditTriggers < ActiveRecord::Migration[7.1]
  def up
    execute <<~SQL
      CREATE OR REPLACE FUNCTION audit_record_change() RETURNS trigger LANGUAGE plpgsql AS $$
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
          IF changed = '{}'::jsonb THEN
            RETURN NULL;
          END IF;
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
    SQL
    execute "CREATE TRIGGER customers_audit AFTER INSERT OR UPDATE OR DELETE ON customers FOR EACH ROW EXECUTE FUNCTION audit_record_change()"
    execute "CREATE TRIGGER orders_audit AFTER INSERT OR UPDATE OR DELETE ON orders FOR EACH ROW EXECUTE FUNCTION audit_record_change()"
    execute "CREATE TRIGGER invoices_audit AFTER INSERT OR UPDATE OR DELETE ON invoices FOR EACH ROW EXECUTE FUNCTION audit_record_change()"
  end

  def down
    %w[customers orders invoices].each { |table| execute "DROP TRIGGER #{table}_audit ON #{table}" }
    execute "DROP FUNCTION audit_record_change()"
  end
end
