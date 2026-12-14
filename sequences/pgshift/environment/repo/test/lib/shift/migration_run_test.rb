require "test_helper"

module Shift
  # A SafeMigration run for real against crateline_test: its schema changes happen in the test's
  # transaction (and are rolled back with it), while its steps go to the shift ledger through the
  # ledger's own connection, so those rows are committed and removed after each test.
  class MigrationRunTest < ActiveSupport::TestCase
    VERSION = 20990109000000

    class CreateRunProbe < Shift::SafeMigration
      shift "0099-run-probe"
      phase :expand

      def change
        create_table :run_probe do |t|
          t.string :code, null: false
        end
        add_column :run_probe, :label, :string
        add_index :run_probe, :code, unique: true
      end
    end

    class BrokenProbe < Shift::SafeMigration
      shift "0099-broken-probe"
      phase :expand

      def change
        create_table :broken_probe
        add_column :no_such_table, :label, :string
      end
    end

    def ledger_rows
      ActiveRecord::Base.connection.select_all(
        "SELECT step, shift, phase, op, state, error FROM shift_ledger WHERE version = '#{VERSION}' ORDER BY step"
      ).to_a
    end

    # In a savepoint of its own, so a failed statement leaves the test's transaction usable.
    def run_up(klass)
      migration = klass.new(klass.name.demodulize, VERSION)
      migration.verbose = false
      ActiveRecord::Base.transaction(requires_new: true) { migration.migrate(:up) }
    end

    teardown do
      ledger = Ledger.open
      ledger.instance_variable_get(:@conn).exec_params("DELETE FROM shift_ledger WHERE version = $1", [VERSION.to_s])
      ledger.close
    end

    test "each schema statement is a step, numbered and recorded done" do
      run_up(CreateRunProbe)
      rows = ledger_rows
      assert_equal [1, 2, 3], rows.map { |r| r["step"].to_i }
      assert_equal ["create_table run_probe", "add_column run_probe", "add_index run_probe"], rows.map { |r| r["op"] }
      assert(rows.all? { |r| r["state"] == "done" && r["shift"] == "0099-run-probe" && r["phase"] == "expand" })
      assert_equal %w[code id label], ActiveRecord::Base.connection.columns(:run_probe).map(&:name).sort
      assert ActiveRecord::Base.connection.index_exists?(:run_probe, :code, unique: true)
    end

    test "a step that fails is recorded with its error" do
      error = assert_raises(StandardError) { run_up(BrokenProbe) }
      assert_match(/no_such_table/, error.message)
      rows = ledger_rows
      assert_equal [1, 2], rows.map { |r| r["step"].to_i }
      assert_equal "failed", rows.last["state"]
      assert_match(/\AActiveRecord::StatementInvalid: PG::UndefinedTable/, rows.last["error"])
      assert_equal 1, rows.last["error"].lines.size
    end

    test "the ledger names the operation's first argument only" do
      run_up(CreateRunProbe)
      assert(ledger_rows.none? { |r| r["op"].include?("unique") })
    end
  end
end
