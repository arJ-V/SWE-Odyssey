require "test_helper"

module Shift
  # The house's migration helpers (Shift::Helpers) against crateline_test, on tables the test creates in
  # its own transaction. A migration built here has no ledger, so each helper runs as a plain step.
  class HelpersTest < ActiveSupport::TestCase
    def migration(in_phase: :expand, ddl_transaction: true)
      klass = Class.new(Shift::SafeMigration) do
        shift "0099-helpers-test"
        phase in_phase
        disable_ddl_transaction! unless ddl_transaction
      end
      klass.new("HelpersTest", 20990105000000).tap { |m| m.verbose = false }
    end

    def sql(text) = ActiveRecord::Base.connection.execute(text)
    def value(text) = ActiveRecord::Base.connection.select_value(text)

    def triggers_on(table)
      ActiveRecord::Base.connection.select_values(<<~SQL)
        SELECT tgname FROM pg_trigger WHERE tgrelid = '#{table}'::regclass AND NOT tgisinternal ORDER BY tgname
      SQL
    end

    setup do
      sql("CREATE TABLE helper_probe (id bigserial PRIMARY KEY, old_label text, new_label text, grade integer)")
    end

    test "sync_columns keeps both columns equal while both exist" do
      migration.sync_columns(:helper_probe, from: :old_label, to: :new_label)
      assert_equal %w[shift_sync_helper_probe_old_label_new_label_insert shift_sync_helper_probe_old_label_new_label_update],
                   triggers_on("helper_probe")

      sql("INSERT INTO helper_probe (old_label) VALUES ('from old')")
      sql("INSERT INTO helper_probe (new_label) VALUES ('from new')")
      assert_equal [["from old", "from old"], ["from new", "from new"]],
                   ActiveRecord::Base.connection.select_rows("SELECT old_label, new_label FROM helper_probe ORDER BY id")

      sql("UPDATE helper_probe SET new_label = 'renamed' WHERE old_label = 'from old'")
      assert_equal "renamed", value("SELECT old_label FROM helper_probe WHERE new_label = 'renamed'")
      sql("UPDATE helper_probe SET old_label = 'back' WHERE new_label = 'renamed'")
      assert_equal "back", value("SELECT new_label FROM helper_probe WHERE old_label = 'back'")
    end

    test "an update that sets neither column leaves both alone" do
      migration.sync_columns(:helper_probe, from: :old_label, to: :new_label)
      sql("INSERT INTO helper_probe (old_label, grade) VALUES ('kept', 1)")
      sql("UPDATE helper_probe SET grade = 2")
      assert_equal [["kept", "kept", 2]],
                   ActiveRecord::Base.connection.select_rows("SELECT old_label, new_label, grade FROM helper_probe")
    end

    test "drop_sync removes what sync_columns made" do
      m = migration
      m.sync_columns(:helper_probe, from: :old_label, to: :new_label)
      m.drop_sync(:helper_probe, from: :old_label, to: :new_label)
      assert_empty triggers_on("helper_probe")
      assert_nil value("SELECT 1 FROM pg_proc WHERE proname = 'shift_sync_helper_probe_old_label_new_label'")
      sql("INSERT INTO helper_probe (old_label) VALUES ('alone')")
      assert_nil value("SELECT new_label FROM helper_probe")
    end

    test "backfill_in_batches updates the matching rows, batch by batch" do
      sql("INSERT INTO helper_probe (old_label, grade) SELECT 'row ' || n, n FROM generate_series(1, 25) AS n")
      migration(in_phase: :backfill, ddl_transaction: false)
        .backfill_in_batches(:helper_probe, set: "new_label = upper(old_label)", where: "grade % 2 = 0", batch: 10)
      assert_equal 12, value("SELECT count(*) FROM helper_probe WHERE new_label IS NOT NULL").to_i
      assert_equal "ROW 24", value("SELECT new_label FROM helper_probe WHERE grade = 24")
      assert_nil value("SELECT new_label FROM helper_probe WHERE grade = 25")
    end

    test "backfill_in_batches on an empty table does nothing" do
      migration(in_phase: :backfill, ddl_transaction: false)
        .backfill_in_batches(:helper_probe, set: "grade = 0", where: "true")
      assert_equal 0, value("SELECT count(*) FROM helper_probe").to_i
    end

    test "backfill_in_batches belongs in a backfill without a DDL transaction" do
      error = assert_raises(ArgumentError) do
        migration(in_phase: :expand, ddl_transaction: false).backfill_in_batches(:helper_probe, set: "grade = 1", where: "true")
      end
      assert_match(/phase :backfill/, error.message)
      error = assert_raises(ArgumentError) do
        migration(in_phase: :backfill).backfill_in_batches(:helper_probe, set: "grade = 1", where: "true")
      end
      assert_match(/disable_ddl_transaction!/, error.message)
    end

    test "add_index_concurrently needs disable_ddl_transaction!" do
      error = assert_raises(ArgumentError) { migration.add_index_concurrently(:helper_probe, :grade, name: "helper_probe_grade") }
      assert_match(/cannot run in a transaction/, error.message)
      assert_nil value("SELECT 1 FROM pg_class WHERE relname = 'helper_probe_grade'")
    end

    test "schema statements of a migration are steps too" do
      m = migration
      m.add_column(:helper_probe, :note, :text)
      assert_includes ActiveRecord::Base.connection.columns(:helper_probe).map(&:name), "note"
      assert_includes SafeMigration::STEP_METHODS, :add_column
      assert_includes SafeMigration::STEP_METHODS, :execute
    end
  end
end
