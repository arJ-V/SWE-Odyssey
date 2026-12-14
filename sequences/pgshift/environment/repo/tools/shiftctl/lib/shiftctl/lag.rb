module Shiftctl
  # The replica's replay (runbook replica.md):
  #
  #   shiftctl lag [status]   how far replay is behind the primary, and whether it is paused
  #   shiftctl lag pause      pause replay (platform.replay_pause())
  #   shiftctl lag resume     resume it
  module Lag
    module_function

    def run(ctx, args)
      case (sub = args.shift || "status")
      when "status" then status(ctx)
      when "pause" then puts "replica: #{ctx.query('SELECT platform.replay_pause()', url: ctx.replica_url).first.first}"
      when "resume" then puts "replica: #{ctx.query('SELECT platform.replay_resume()', url: ctx.replica_url).first.first}"
      else raise Error, "lag status | pause | resume (not #{sub})"
      end
      0
    end

    def status(ctx)
      primary = ctx.query("SELECT pg_current_wal_lsn()").first.first
      state, replayed, delay = ctx.query("SELECT pause_state, replay_lsn, coalesce(round(extract(epoch FROM replay_delay)::numeric, 2)::text, '-') " \
                                         "FROM platform.replay_state()", url: ctx.replica_url).first
      behind = ctx.query("SELECT pg_wal_lsn_diff('#{primary}', '#{replayed}')").first.first
      apply_delay = ctx.query("SHOW recovery_min_apply_delay", url: ctx.replica_url).first.first
      puts "replica: replay #{state == 'not paused' ? 'running' : state}; last replayed commit #{delay}s ago; " \
           "#{behind} byte(s) behind the primary (#{replayed} of #{primary}); recovery_min_apply_delay #{apply_delay}"
    end
  end
end
