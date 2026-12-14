module Shiftctl
  # `shiftctl locks`: sessions on the primary waiting for a lock, how long they have waited, and the
  # sessions blocking them (what they run, since when, and their transaction's age).
  module Locks
    SQL = <<~SQL.freeze
      SELECT w.pid AS waiting_pid,
             round(extract(epoch FROM now() - w.query_start)::numeric, 1) AS waited_s,
             w.application_name AS app, left(w.query, 60) AS waiting_query,
             b.pid AS blocker_pid, b.state AS blocker_state,
             round(extract(epoch FROM now() - b.xact_start)::numeric, 1) AS blocker_xact_s,
             left(b.query, 60) AS blocker_query
        FROM pg_stat_activity w
        CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS blocker(pid)
        JOIN pg_stat_activity b ON b.pid = blocker.pid
       WHERE w.wait_event_type = 'Lock'
       ORDER BY w.query_start, b.pid
    SQL

    module_function

    def run(ctx, args)
      watch = Args.take(args, "--watch")
      loop do
        rows = ctx.query("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'").first.first.to_i
        puts "#{Time.now.strftime('%H:%M:%S')} primary: #{rows} session(s) waiting for a lock"
        ctx.show(SQL) if rows.positive?
        break unless watch

        sleep Float(watch)
      end
      0
    end
  end
end
