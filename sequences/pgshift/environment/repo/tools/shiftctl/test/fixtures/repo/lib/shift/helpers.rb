module Shift
  module Helpers
    def add_index_concurrently(table, columns, name:)
      step(:add_index_concurrently, "#{table}.#{name}") { execute("...") }
    end

    def sync_columns(table, from:, to:) = step(:sync_columns, table) { execute("...") }
    def drop_sync(table, from:, to:) = step(:drop_sync, table) { execute("...") }
    def backfill_in_batches(table, set:, where:, batch: 1000) = step(:backfill_in_batches, table) { nil }

    private

    def sync_function(table, from, to) = "shift_sync_#{table}_#{from}_#{to}"
  end
end
