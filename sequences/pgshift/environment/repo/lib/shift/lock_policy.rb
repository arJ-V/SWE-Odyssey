module Shift
  # The house's lock policy for migration steps (ADR 0001).
  #
  # A transactional migration runs in the one transaction Rails opens for it; the policy is set for
  # that transaction. The steps of a migration with `disable_ddl_transaction!` run one by one on the
  # release connection; the policy is set on that connection around each step.
  module LockPolicy
    # No step may run longer than this.
    STATEMENT_TIMEOUT = "15min"

    module_function

    def around_migration(migration, connection)
      connection.execute("SET LOCAL statement_timeout = '#{STATEMENT_TIMEOUT}'") if migration.transactional?
      yield
    end

    def around_step(migration, connection)
      return yield if migration.transactional?

      connection.execute("SET statement_timeout = '#{STATEMENT_TIMEOUT}'")
      begin
        yield
      ensure
        connection.execute("RESET statement_timeout")
      end
    end
  end
end
