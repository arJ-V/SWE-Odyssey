require_relative "plan"

module Shiftctl
  # `shiftctl release`: applies the pending migrations of the working tree to the local database the
  # way the deploy pipeline does (ADR 0003): one `bin/rails db:migrate:up VERSION=<v>` per migration,
  # with the `release` environment of config/processes.yml, expand and backfill first, contract last.
  # Stops at the first migration that fails. `shiftctl rehearse` does the same with both app versions
  # serving under load.
  module Release
    module_function

    def run(ctx, _args)
      plan = Plan.compute(ctx, ctx.applied_versions)
      plan.refusals.each { |line| puts line }
      return 1 if plan.refusals.any?
      return puts("release: nothing to release") || 0 if plan.pending.empty?

      %i[expand backfill contract].each do |phase|
        plan.by_phase(phase).each { |m| return 1 unless apply(ctx, m) }
      end
      puts "release: #{plan.pending.size} migration(s) applied"
      0
    end

    def command(ctx, version)
      ctx.process("release").fetch("command").split + ["VERSION=#{version}"]
    end

    # One migration through the app's own runner; prints its ledger rows afterwards.
    def apply(ctx, m, out: $stdout)
      out.puts "release: #{m.phase} #{m.version} #{m.shift} (#{m.rel})"
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      ok = system(ctx.env_for("release"), *command(ctx, m.version), chdir: ctx.root)
      took = Process.clock_gettime(Process::CLOCK_MONOTONIC) - started
      ledger(ctx, m.version).each { |row| out.puts "  step #{row[0]}  #{row[1]}  attempts #{row[2]}  #{row[3]}#{"  #{row[4]}" unless row[4].empty?}" }
      out.puts(ok ? format("release: %s applied in %.1fs", m.version, took) : "release: #{m.version} failed; later migrations not applied")
      ok
    end

    def ledger(ctx, version)
      ctx.query("SELECT step, state, attempts, op, coalesce(error, '') FROM shift_ledger WHERE version = '#{version.to_i}' ORDER BY step")
    rescue Error
      []
    end
  end
end
