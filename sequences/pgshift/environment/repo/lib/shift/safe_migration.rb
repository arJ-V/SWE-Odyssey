module Shift
  # The base class of every migration since 2025 (ADR 0001). A migration declares the shift it belongs
  # to and its phase:
  #
  #   class AddNotesToOrders < Shift::SafeMigration
  #     shift "0021-order-notes"
  #     phase :expand
  #
  #     def change
  #       add_column :orders, :notes, :text
  #     end
  #   end
  #
  # SafeMigration runs a migration as numbered steps, one per schema statement or helper call
  # (Shift::Helpers), records each step in the shift ledger (Shift::Ledger, ADR 0002) and runs each
  # under the house's lock policy (Shift::LockPolicy), which keeps releases safe to re-run. Releases
  # apply migrations by phase (ADR 0003); `shiftctl lint` checks what a migration may do in its phase.
  class SafeMigration < ActiveRecord::Migration[8.0]
    include Shift::Helpers

    PHASES = %i[expand backfill contract].freeze

    # Schema statements that are a step of their own (each helper of Shift::Helpers is one too).
    STEP_METHODS = %i[
      create_table drop_table rename_table change_table create_join_table drop_join_table
      add_column remove_column remove_columns rename_column change_column change_column_null
      change_column_default change_column_comment change_table_comment
      add_index remove_index rename_index add_reference remove_reference
      add_foreign_key remove_foreign_key add_check_constraint remove_check_constraint
      add_timestamps remove_timestamps execute
    ].freeze

    class << self
      def shift(id = nil)
        return @shift_id if id.nil?

        @shift_id = id.to_s
      end

      def phase(name = nil)
        return @phase if name.nil?
        raise ArgumentError, "phase must be one of #{PHASES.join(', ')}, not #{name.inspect}" unless PHASES.include?(name)

        @phase = name
      end
    end

    STEP_METHODS.each do |name|
      define_method(name) do |*args, **options, &block|
        step(name, args.first) { method_missing(name, *args, **options, &block) }
      end
    end

    def exec_migration(conn, direction)
      @ledger = Ledger.open
      @step_number = 0
      @step_depth = 0
      LockPolicy.around_migration(self, conn) { super }
    ensure
      @ledger&.close
      @ledger = nil
    end

    def shift_id = self.class.shift
    def shift_phase = self.class.phase
    def transactional? = !self.class.disable_ddl_transaction

    private

    # One step: numbered in the order the migration makes it, recorded in the ledger, run under the
    # lock policy. A call made inside a step (a helper's own statements) is part of that step.
    def step(op, target = nil)
      return yield if @ledger.nil? || @step_depth.positive?

      @step_number += 1
      number = @step_number
      label = [op, target].compact.join(" ")
      if @ledger.recorded?(version, number)
        say "step #{number} (#{label}) is in the shift ledger already; skipped"
        return
      end
      @ledger.start(version, number, shift: shift_id, phase: shift_phase, op: label)
      @step_depth += 1
      begin
        result = LockPolicy.around_step(self, connection) { yield }
      rescue StandardError => e
        @ledger.finish(version, number, "failed", error: "#{e.class}: #{e.message}".lines.first.to_s.strip)
        raise
      ensure
        @step_depth -= 1
      end
      @ledger.finish(version, number, "done")
      result
    end
  end
end
