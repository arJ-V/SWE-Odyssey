module Crateline
  # The house's way to serialize work across processes (ADR 0007): a Postgres advisory lock, taken
  # with pg_advisory_lock and given back with pg_advisory_unlock around the block, on the writing
  # connection this thread holds. Used by invoice numbering.
  module Locks
    module_function

    def with_lock(name)
      conn = ActiveRecord::Base.connected_to(role: :writing) { ApplicationRecord.lease_connection }
      key = conn.quote(name)
      conn.select_value("SELECT pg_advisory_lock(hashtext(#{key}))")
      begin
        yield
      ensure
        conn.select_value("SELECT pg_advisory_unlock(hashtext(#{key}))")
      end
    end
  end
end
