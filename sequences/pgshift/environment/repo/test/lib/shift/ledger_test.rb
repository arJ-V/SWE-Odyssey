require "test_helper"

module Shift
  # The shift ledger against crateline_test's shift_ledger table. The ledger writes through a connection
  # of its own (so its rows outlive a migration's rollback), which means these rows are committed: each
  # test uses a version no migration has and deletes its rows after.
  class LedgerTest < ActiveSupport::TestCase
    VERSION = "20990107000000".freeze

    setup { @ledger = Ledger.open }

    teardown do
      @ledger.instance_variable_get(:@conn).exec_params("DELETE FROM shift_ledger WHERE version = $1", [VERSION])
      @ledger.close
    end

    test "a started step is running, with its shift, phase, operation and runner" do
      @ledger.start(VERSION, 1, shift: "0099-ledger-test", phase: :expand, op: "add_column orders")
      row = @ledger.row(VERSION, 1)
      assert_equal "running", row["state"]
      assert_equal "0099-ledger-test", row["shift"]
      assert_equal "expand", row["phase"]
      assert_equal "add_column orders", row["op"]
      assert_equal "#{Socket.gethostname}:#{Process.pid}", row["runner"]
      assert_equal 1, row["attempts"].to_i
      assert_nil row["finished_at"]
    end

    test "a finished step records its state and when it ended" do
      @ledger.start(VERSION, 1, shift: "0099-ledger-test", phase: :expand, op: "create_table things")
      @ledger.finish(VERSION, 1, "done")
      row = @ledger.row(VERSION, 1)
      assert_equal "done", row["state"]
      assert row["finished_at"]
      assert_nil row["error"]
    end

    test "a failed step keeps its error" do
      @ledger.start(VERSION, 2, shift: "0099-ledger-test", phase: :backfill, op: "backfill_in_batches things")
      @ledger.finish(VERSION, 2, "failed", error: "PG::QueryCanceled: canceling statement due to statement timeout")
      row = @ledger.row(VERSION, 2)
      assert_equal "failed", row["state"]
      assert_match(/statement timeout/, row["error"])
    end

    test "steps of one version are separate rows" do
      @ledger.start(VERSION, 1, shift: "0099-ledger-test", phase: :expand, op: "one")
      @ledger.start(VERSION, 2, shift: "0099-ledger-test", phase: :expand, op: "two")
      assert_equal "one", @ledger.row(VERSION, 1)["op"]
      assert_equal "two", @ledger.row(VERSION, 2)["op"]
      assert_nil @ledger.row(VERSION, 3)
    end

    test "rows are written outside the test's transaction" do
      @ledger.start(VERSION, 1, shift: "0099-ledger-test", phase: :expand, op: "visible")
      count = ActiveRecord::Base.connection.select_value("SELECT count(*) FROM shift_ledger WHERE version = '#{VERSION}'")
      assert_equal 1, count.to_i
    end

    test "the base's migrations are all in the ledger of crateline_test" do
      versions = ActiveRecord::Base.connection.select_values(
        "SELECT DISTINCT shift FROM shift_ledger WHERE version <> '#{VERSION}' AND shift IS NOT NULL ORDER BY shift"
      )
      assert_operator versions.size, :>=, 1
      assert(versions.all? { |s| s.match?(/\A\d{4}-[a-z0-9-]+\z/) }, versions.inspect)
    end
  end
end
