require_relative "plan"
require_relative "up"

module Shiftctl
  # `shiftctl status [--all]`: the shift ledger (the latest releases' steps; --all for every row),
  # the pending migrations and the processes `shiftctl up` started.
  module Status
    module_function

    def run(ctx, args)
      limit = Args.flag(args, "--all") ? "" : "LIMIT 25"
      ctx.show(<<~SQL, title: "shift ledger:")
        SELECT version, step, shift, phase, state, attempts, runner, op, left(coalesce(error, ''), 60) AS error, finished_at
          FROM shift_ledger ORDER BY version DESC, step #{limit}
      SQL
      plan = Plan.compute(ctx, ctx.applied_versions)
      puts "pending migrations: #{plan.pending.empty? ? 'none' : ''}"
      plan.pending.each { |m| puts "  #{m.phase}  #{m.version}  #{m.shift}  #{m.rel}" }
      plan.refusals.each { |line| puts "  #{line}" }
      puts "processes:"
      Up.running(ctx).each { |name, pid, alive| puts "  #{name}  pid #{pid}  #{alive ? 'running' : 'gone'}" }
      0
    end
  end
end
