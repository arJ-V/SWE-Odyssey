module Shiftctl
  # Holds something open on the database for a while, to reproduce what a long reader does to a release:
  #
  #   shiftctl hold lock TABLE [--mode "ACCESS SHARE"] [--seconds 60] [--replica]
  #       a transaction that takes the lock on TABLE and keeps it
  #   shiftctl hold snapshot [TABLE] [--seconds 60] [--replica]
  #       a REPEATABLE READ transaction that has read TABLE (default orders) and keeps its snapshot
  #
  # Primary by default (through the release connection); --replica holds it on the replica. Ctrl-C
  # ends the hold early.
  module Hold
    MODES = ["ACCESS SHARE", "ROW SHARE", "ROW EXCLUSIVE", "SHARE UPDATE EXCLUSIVE", "SHARE",
             "SHARE ROW EXCLUSIVE", "EXCLUSIVE", "ACCESS EXCLUSIVE"].freeze

    module_function

    def run(ctx, args)
      kind = args.shift
      seconds = Float(Args.take(args, "--seconds", "60"))
      url = Args.flag(args, "--replica") ? ctx.replica_url : ctx.primary_url
      mode = Args.take(args, "--mode", "ACCESS SHARE").upcase
      table = args.shift
      sql = case kind
            when "lock"
              raise Error, "hold lock TABLE [--mode MODE] [--seconds N] [--replica]" unless table
              raise Error, "hold: --mode must be one of #{MODES.join(', ')}" unless MODES.include?(mode)

              "BEGIN;\nLOCK TABLE #{ident(table)} IN #{mode} MODE;\n"
            when "snapshot"
              "BEGIN ISOLATION LEVEL REPEATABLE READ;\nSELECT count(*) AS rows_seen FROM #{ident(table || 'orders')};\n"
            else
              raise Error, "hold lock TABLE ... | hold snapshot [TABLE] ..."
            end
      sql += "SELECT pg_backend_pid() AS holder_pid, now() AS since;\nSELECT pg_sleep(#{seconds});\nCOMMIT;\n"
      where = url == ctx.replica_url ? "replica" : "primary"
      puts "hold: #{kind} #{table || 'orders'}#{" (#{mode})" if kind == 'lock'} on the #{where} for #{seconds.round(1)}s; Ctrl-C ends it"
      pid = Process.spawn("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", url, in: IO.pipe.tap { |r, w| w.write(sql); w.close }.first)
      trap("INT") { Process.kill("TERM", pid) rescue nil }
      Process.wait(pid)
      puts "hold: released"
      0
    end

    def ident(name)
      raise Error, "hold: #{name.inspect} is not a table name" unless name.match?(/\A[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?\z/)

      name
    end
  end
end
