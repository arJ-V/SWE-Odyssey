require "test_helper"

module Shift
  class SafeMigrationTest < ActiveSupport::TestCase
    # A ledger in memory: rows by [version, step].
    class FakeLedger
      attr_reader :rows

      def initialize(rows = {}) = @rows = rows
      def recorded?(version, step) = @rows.key?([version.to_s, step])
      def start(version, step, **info) = @rows[[version.to_s, step]] = info.merge(state: "running")
      def finish(version, step, state, error: nil) = @rows[[version.to_s, step]].merge!(state: state, error: error)
    end

    class Sample < Shift::SafeMigration
      shift "0099-sample"
      phase :expand

      attr_reader :ran

      def initialize
        super("Sample", 20990101000000)
        @ran = []
      end

      def with_ledger(ledger)
        @ledger = ledger
        @step_number = 0
        @step_depth = 0
        self
      end

      def two_steps
        step(:first) { @ran << 1 }
        step(:second) { @ran << 2 }
      end
    end

    test "declarations" do
      assert_equal "0099-sample", Sample.shift
      assert_equal :expand, Sample.phase
      assert_raises(ArgumentError) { Class.new(Shift::SafeMigration) { phase :later } }
    end

    test "steps are numbered and recorded" do
      ledger = FakeLedger.new
      migration = Sample.new.with_ledger(ledger)
      migration.send(:two_steps)
      assert_equal [1, 2], migration.ran
      assert_equal %w[done done], [ledger.rows[["20990101000000", 1]][:state], ledger.rows[["20990101000000", 2]][:state]]
    end

    test "a re-run resumes after the steps in the ledger" do
      ledger = FakeLedger.new({ ["20990101000000", 1] => { state: "done" } })
      migration = Sample.new.with_ledger(ledger)
      migration.send(:two_steps)
      assert_equal [2], migration.ran
    end

    test "a failed step is recorded and raises" do
      ledger = FakeLedger.new
      migration = Sample.new.with_ledger(ledger)
      assert_raises(RuntimeError) { migration.send(:step, :boom) { raise "no" } }
      assert_equal "failed", ledger.rows[["20990101000000", 1]][:state]
    end
  end
end
