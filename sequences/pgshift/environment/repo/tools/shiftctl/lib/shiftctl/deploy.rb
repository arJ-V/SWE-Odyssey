module Shiftctl
  # `shiftctl deploy --all | --component NAME [--component NAME ...]`: brings the local database to the
  # tree's state. Components, in this order for --all:
  #   schema   pending migrations, in version order, through the app's migration runner (db:migrate)
  #   seed     the local stack's seed data (idempotent)
  #   flags    a feature_flags row per customer for each flag in config/flags.yml
  # It starts no process (`shiftctl up` does). Releases go through `shiftctl release`.
  module Deploy
    COMPONENTS = { "schema" => "db:migrate", "seed" => "crateline:seed", "flags" => "crateline:flags" }.freeze

    module_function

    def run(ctx, args)
      names = []
      names.concat(COMPONENTS.keys) if Args.flag(args, "--all")
      while (name = Args.take(args, "--component"))
        names << name
      end
      raise Error, "deploy: --all or --component NAME (#{COMPONENTS.keys.join(', ')})" if names.empty?

      unknown = names - COMPONENTS.keys
      raise Error, "deploy: unknown component #{unknown.join(', ')} (#{COMPONENTS.keys.join(', ')})" if unknown.any?

      tasks = names.uniq.map { |n| COMPONENTS.fetch(n) }
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      ok = ctx.rails(*tasks)
      took = Process.clock_gettime(Process::CLOCK_MONOTONIC) - started
      puts format("deploy: %s %s in %.1fs", names.uniq.join(", "), ok ? "done" : "FAILED", took)
      ok ? 0 : 1
    end
  end
end
