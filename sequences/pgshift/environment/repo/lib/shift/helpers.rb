module Shift
  # The house's migration helpers (ADR 0001), available in every Shift::SafeMigration. Each call is one
  # step of the migration.
  module Helpers
    # CREATE INDEX CONCURRENTLY IF NOT EXISTS: builds without blocking writes. Needs
    # `disable_ddl_transaction!` (a concurrent build cannot run in a transaction).
    def add_index_concurrently(table, columns, name:, where: nil, unique: false, using: nil)
      unless self.class.disable_ddl_transaction
        raise ArgumentError, "add_index_concurrently needs disable_ddl_transaction! (CREATE INDEX CONCURRENTLY cannot run in a transaction)"
      end

      cols = Array(columns).map { |c| connection.quote_column_name(c) }.join(", ")
      sql = +"CREATE #{'UNIQUE ' if unique}INDEX CONCURRENTLY IF NOT EXISTS #{connection.quote_column_name(name)} " \
             "ON #{connection.quote_table_name(table)}"
      sql << " USING #{using}" if using
      sql << " (#{cols})"
      sql << " WHERE #{where}" if where
      step(:add_index_concurrently, "#{table}.#{name}") { execute(sql) }
    end

    # Keeps two columns of one table equal while both exist (the expand of a rename): a BEFORE INSERT
    # and a BEFORE UPDATE trigger. A write that sets one column sets the other; an insert that names
    # only one fills the other before constraints are checked.
    def sync_columns(table, from:, to:)
      fn = sync_function(table, from, to)
      step(:sync_columns, "#{table}.#{from}->#{to}") do
        execute <<~SQL
          CREATE OR REPLACE FUNCTION #{fn}() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN
            IF TG_OP = 'INSERT' THEN
              IF NEW.#{to} IS NULL THEN NEW.#{to} := NEW.#{from};
              ELSIF NEW.#{from} IS NULL THEN NEW.#{from} := NEW.#{to};
              END IF;
            ELSIF NEW.#{from} IS DISTINCT FROM OLD.#{from} THEN
              NEW.#{to} := NEW.#{from};
            ELSIF NEW.#{to} IS DISTINCT FROM OLD.#{to} THEN
              NEW.#{from} := NEW.#{to};
            END IF;
            RETURN NEW;
          END $$;
          CREATE TRIGGER #{fn}_insert BEFORE INSERT ON #{table} FOR EACH ROW EXECUTE FUNCTION #{fn}();
          CREATE TRIGGER #{fn}_update BEFORE UPDATE ON #{table} FOR EACH ROW EXECUTE FUNCTION #{fn}();
        SQL
      end
    end

    # Removes what sync_columns made (the contract of a rename).
    def drop_sync(table, from:, to:)
      fn = sync_function(table, from, to)
      step(:drop_sync, "#{table}.#{from}->#{to}") do
        execute <<~SQL
          DROP TRIGGER IF EXISTS #{fn}_insert ON #{table};
          DROP TRIGGER IF EXISTS #{fn}_update ON #{table};
          DROP FUNCTION IF EXISTS #{fn}();
        SQL
      end
    end

    # UPDATE <table> SET <set> WHERE <where>, in batches of `batch` ids, each batch its own transaction,
    # tagged for the audit trail as shift:<shift id>. Phase :backfill, with `disable_ddl_transaction!`.
    def backfill_in_batches(table, set:, where:, batch: 1000)
      raise ArgumentError, "backfill_in_batches belongs in phase :backfill" unless self.class.phase == :backfill
      unless self.class.disable_ddl_transaction
        raise ArgumentError, "backfill_in_batches needs disable_ddl_transaction! (each batch is its own transaction)"
      end

      step(:backfill_in_batches, table) do
        low, high = connection.select_rows("SELECT min(id), max(id) FROM #{connection.quote_table_name(table)}").first
        rows = batches = 0
        actor = connection.quote(Crateline::Actor.for_shift(self.class.shift))
        while low && low <= high
          upper = low + batch - 1
          connection.transaction do
            connection.execute("SET LOCAL crateline.actor = #{actor}")
            rows += connection.update("UPDATE #{connection.quote_table_name(table)} SET #{set} " \
                                      "WHERE id BETWEEN #{low.to_i} AND #{upper.to_i} AND (#{where})")
          end
          batches += 1
          low = upper + 1
        end
        say "#{rows} row(s) in #{batches} batch(es)", true
      end
    end

    # The legacy audit trigger (ADR 0005) on a table: one audit.audit_events row per changed row.
    def create_audit_trigger(table)
      step(:create_audit_trigger, table) do
        execute "CREATE TRIGGER #{table}_audit AFTER INSERT OR UPDATE OR DELETE ON #{table} " \
                "FOR EACH ROW EXECUTE FUNCTION audit_record_change()"
      end
    end

    # Marks a column so the audit trigger writes "[redacted]" instead of its value (ADR 0005).
    def redact_in_audit(table, column)
      step(:redact_in_audit, "#{table}.#{column}") do
        execute "COMMENT ON COLUMN #{connection.quote_table_name(table)}.#{connection.quote_column_name(column)} IS 'audit:redact'"
      end
    end

    private

    def sync_function(table, from, to) = "shift_sync_#{table}_#{from}_#{to}"
  end
end
