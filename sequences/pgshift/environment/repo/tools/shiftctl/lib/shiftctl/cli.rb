require_relative "util"
require_relative "lint"
require_relative "verify"
require_relative "plan"
require_relative "release"
require_relative "deploy"
require_relative "status"
require_relative "up"
require_relative "load"
require_relative "rehearse"
require_relative "locks"
require_relative "hold"
require_relative "lag"
require_relative "pool"
require_relative "dev"
require_relative "explain"
require_relative "audit"
require_relative "export"

module Shiftctl
  USAGE = <<~TEXT.freeze
    usage: bin/shiftctl <command> [options]     (--root DIR: another checkout of this repository)

      deploy --all | --component NAME   migrations (schema), seed data (seed), flag rows (flags)
      up [--with-exporter] | down      start or stop web, worker (and the staging exporter)
      status [--all]                    shift ledger, pending migrations, processes
      lint                              the migration rules (ADR 0001)
      verify                            lint and the registry rules: the gate every change passes
      plan [--applied V,...]            the pending migrations as a release applies them
      plan --explain [VERSION ...|--all]  each step of them with the lock it takes, read from the text
      release                           apply them to the local database, phase by phase
      rehearse [options]                a release with both app versions serving under load, on a
                                        fresh copy of production (--live: on the local database)
      schema-cache [--from-migrations]  regenerate db/schema_cache.yml (from crateline_test, built by
                                        the migrations alone, or from the local database)
      dev seed | keys | drop-test       reference data for an empty database (db/seeds/dev/); the
                                        development keys; drop crateline_test
      test [--setup] [FILES]            the tests, against crateline_test (--setup: create it first)
      load [--clients N --seconds S --mix read=60,write=30,pdf=10]
      locks [--watch SECONDS]           lock waits on the primary and their blockers
      hold lock TABLE | hold snapshot [TABLE]   keep a lock or a snapshot open (--seconds, --replica)
      lag [status|pause|resume]         the replica's replay
      pool [--pools | --config]         PgBouncer's pools and clients, or its settings and databases
      audit TABLE ID [--state] | audit --actor ACTOR   a row's audit trail, or what an actor changed
      export status | export check YYYY-MM    the statement export's runs, or one month's files
  TEXT

  class CLI
    def initialize(argv, root:)
      @argv = argv
      @root = root
    end

    def run
      root = Args.take(@argv, "--root", @root)
      command = @argv.shift
      ctx = Context.new(root)
      case command
      when "deploy" then Deploy.run(ctx, @argv)
      when "up" then Up.run(ctx, @argv)
      when "down" then Up.down(ctx, @argv)
      when "status" then Status.run(ctx, @argv)
      when "lint" then Lint.run(ctx, @argv)
      when "verify" then Verify.run(ctx, @argv)
      when "plan" then Args.flag(@argv, "--explain") ? Explain.run(ctx, @argv) : Plan.run(ctx, @argv)
      when "release" then Release.run(ctx, @argv)
      when "rehearse" then Rehearse.run(ctx, @argv)
      when "schema-cache" then schema_cache(ctx, @argv)
      when "dev" then Dev.run(ctx, @argv)
      when "test" then Dev.test(ctx, @argv)
      when "load" then Load.run(ctx, @argv)
      when "locks" then Locks.run(ctx, @argv)
      when "hold" then Hold.run(ctx, @argv)
      when "lag" then Lag.run(ctx, @argv)
      when "pool" then Pool.run(ctx, @argv)
      when "audit" then Audit.run(ctx, @argv)
      when "export" then Export.run(ctx, @argv)
      when nil, "help", "-h", "--help" then puts(USAGE) || 0
      else
        warn "shiftctl: unknown command #{command}\n#{USAGE}"
        2
      end
    rescue Error => e
      warn "shiftctl: #{e.message}"
      2
    end

    # The dump the release ships (ADR 0003): the tables and columns of the database the tree's migrations
    # build (--from-migrations: crateline_test, migrated first), or of the local database.
    def schema_cache(ctx, args)
      env = ctx.env_for("release")
      if Args.flag(args, "--from-migrations")
        return 1 unless Dev.test_database(ctx)

        env = env.merge(Dev.test_env(ctx)).merge("RAILS_ENV" => "test")
      end
      ok = ctx.rails("db:schema:cache:dump", env: env)
      source = env["RAILS_ENV"] == "test" ? env["CRATELINE_TEST_PRIMARY_URL"] : env["CRATELINE_PRIMARY_URL"]
      puts(ok ? "schema-cache: db/schema_cache.yml regenerated from #{source}" : "schema-cache: FAILED")
      ok ? 0 : 1
    end
  end
end
