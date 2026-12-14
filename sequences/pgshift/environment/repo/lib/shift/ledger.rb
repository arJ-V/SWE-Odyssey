require "socket"

module Shift
  # The shift ledger (ADR 0002): table shift_ledger, one row per migration step, primary key
  # (version, step). Each attempt of a step upserts its row to `running` with the runner
  # (<host>:<pid>), then ends it `done` or `failed` with the error. The ledger writes through a
  # connection of its own, opened from the release environment, so a row survives the rollback of
  # the migration's transaction. `shiftctl status` prints it.
  class Ledger
    def self.open
      config = ActiveRecord::Base.configurations.configs_for(env_name: Rails.env, name: "primary")
      new(PG.connect(config.url || ""))
    end

    def initialize(conn)
      @conn = conn
      @runner = "#{Socket.gethostname}:#{Process.pid}"
    end

    def row(version, step)
      @conn.exec_params("SELECT * FROM shift_ledger WHERE version = $1 AND step = $2", [version.to_s, step]).first
    end

    def recorded?(version, step) = !row(version, step).nil?

    def start(version, step, shift:, phase:, op:)
      @conn.exec_params(<<~SQL, [version.to_s, step, shift, phase.to_s, op, @runner])
        INSERT INTO shift_ledger (version, step, shift, phase, op, state, runner, attempts, error, started_at, finished_at)
        VALUES ($1, $2, $3, $4, $5, 'running', $6, 1, NULL, now(), NULL)
        ON CONFLICT (version, step) DO UPDATE
           SET shift = EXCLUDED.shift, phase = EXCLUDED.phase, op = EXCLUDED.op, state = 'running',
               runner = EXCLUDED.runner, attempts = shift_ledger.attempts + 1, error = NULL,
               started_at = now(), finished_at = NULL
      SQL
    end

    def finish(version, step, state, error: nil)
      @conn.exec_params(<<~SQL, [version.to_s, step, state, error])
        UPDATE shift_ledger SET state = $3, error = $4, finished_at = now() WHERE version = $1 AND step = $2
      SQL
    end

    def close
      @conn.close unless @conn.finished?
    end
  end
end
