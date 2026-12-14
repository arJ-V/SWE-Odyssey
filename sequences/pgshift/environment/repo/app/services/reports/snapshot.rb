module Reports
  # How every staff report reads (ADR 0004): on the replica, in one REPEATABLE READ transaction, so all
  # of a report's figures are taken at the same moment and the primary carries none of the load. A
  # report that is run inside a transaction already (a rake task that opened one, a test) reads in it.
  #
  # Reports read only what the replica has: orders, invoices, payments, stock and the like. Credit
  # control's balance cache is read by credit control's own views on the primary (Credit::AgedDebt).
  module Snapshot
    Taken = Struct.new(:as_of, :seconds, keyword_init: true)

    module_function

    # Runs the block in the report's snapshot and returns [its value, Taken].
    def read
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      value = nil
      as_of = nil
      ActiveRecord::Base.connected_to(role: :reading) do
        within_snapshot do
          as_of = taken_at
          value = yield
        end
      end
      [value, Taken.new(as_of: as_of, seconds: (Process.clock_gettime(Process::CLOCK_MONOTONIC) - started).round(3))]
    end

    def within_snapshot(&block)
      if ApplicationRecord.connection.transaction_open?
        yield
      else
        ApplicationRecord.transaction(isolation: :repeatable_read, &block)
      end
    end

    # When the figures are from: the last transaction the replica has replayed, or now on the primary.
    def taken_at
      ApplicationRecord.connection.select_value("SELECT coalesce(pg_last_xact_replay_timestamp(), now())")
    end
  end
end
